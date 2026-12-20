#!/usr/bin/env python3
"""Gestor gráfico de histórias ilustradas (Conta-me Uma História).

Permite:
  - publicar histórias novas (carregando um Modelo .txt ou preenchendo na janela),
    com opção de pré-visualização (/previa/) ou publicação direta;
  - substituir Texto, Capa, Quiz ou Imagens de uma história já publicada;
  - editar detalhes (Título, Idade, Frase, Estado, Destaque);
  - remover completamente uma história publicada.
"""

from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import os
import re
import shutil
import socket
import sys
import threading
import traceback
import webbrowser
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

TOOLS_DIR = Path(__file__).resolve().parent
ROOT = TOOLS_DIR.parent
DATA_FILE = ROOT / "assets" / "data.js"
BOOKS_DIR = ROOT / "assets" / "books"
DOWNLOADS_DIR = ROOT / "assets" / "downloads"

sys.path.insert(0, str(TOOLS_DIR))

try:
    import add_story        # noqa: E402
    import export_books     # noqa: E402
    import pdf_to_book      # noqa: E402
    import pdf_to_imagens   # noqa: E402
    import pdf_to_quiz      # noqa: E402
except ImportError as exc:
    _r = tk.Tk()
    _r.withdraw()
    messagebox.showerror(
        "Dependências em falta",
        f"Não foi possível carregar os scripts de conversão ({exc}).\n\n"
        "Confirma que tens instaladas as bibliotecas necessárias:\n"
        "pip install pymupdf pillow",
    )
    sys.exit(1)

normalise = add_story.normalise
slugify = add_story.slugify


# ---------- Leitura e escrita cuidadosa de assets/data.js ----------

_JS_TOKEN_RE = re.compile(r'("(?:\\.|[^"\\])*")|(\b[A-Za-z_$][\w$]*\b)\s*:')
_ILLUSTRATED_BLOCK_RE = re.compile(r"(window\.ILLUSTRATED\s*=\s*\[)(.*?)(\r?\n\];)", re.S)
_AUDIO_BLOCK_RE = re.compile(r"window\.AUDIO\s*=\s*\[(.*?)\r?\n\];", re.S)


def _js_obj_to_dict(line: str) -> dict:
    s = line.strip().rstrip(",")

    def repl(m):
        if m.group(1) is not None:
            return m.group(1)
        return f'"{m.group(2)}":'

    s = _JS_TOKEN_RE.sub(repl, s)
    s = re.sub(r",\s*}", "}", s)
    return json.loads(s)


def _format_illustrated_entry(item: dict) -> str:
    """Formata uma linha da lista ILLUSTRATED no estilo padrão do site."""
    order = ("title", "book", "draft", "featured", "blurb", "age", "cover", "quiz", "quizPage", "pictures")
    parts = []
    seen = set()
    for k in order:
        if k in item and item[k] is not None:
            if k in ("draft", "featured") and not item[k]:
                continue
            parts.append(f"{k}: {json.dumps(item[k], ensure_ascii=False)}")
            seen.add(k)
    for k, v in item.items():
        if k not in seen and v is not None:
            parts.append(f"{k}: {json.dumps(v, ensure_ascii=False)}")
    return "  { " + ", ".join(parts) + " },"


def read_stories_and_audios():
    """Devolve (lista de dicts ILLUSTRATED, set de títulos normalizados em AUDIO)."""
    text = DATA_FILE.read_text(encoding="utf-8")
    m_ill = _ILLUSTRATED_BLOCK_RE.search(text)
    if not m_ill:
        raise ValueError("Não encontrei window.ILLUSTRATED em assets/data.js.")

    stories = []
    for raw_line in m_ill.group(2).splitlines():
        s = raw_line.strip()
        if not s or s.startswith("//"):
            continue
        if s.startswith("{"):
            obj = _js_obj_to_dict(s)
            obj["_raw"] = raw_line
            stories.append(obj)

    audio_titles = set()
    m_aud = _AUDIO_BLOCK_RE.search(text)
    if m_aud:
        for t in re.findall(r'title:\s*"((?:\\.|[^"\\])*)"', m_aud.group(1)):
            audio_titles.add(normalise(json.loads(f'"{t}"')))

    return stories, audio_titles


def save_illustrated(stories: list[dict], dirty_slugs: set[str]):
    """Grava window.ILLUSTRATED mantendo intactas as linhas não alteradas."""
    text = DATA_FILE.read_text(encoding="utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    m_ill = _ILLUSTRATED_BLOCK_RE.search(text)
    if not m_ill:
        raise ValueError("Não encontrei window.ILLUSTRATED em assets/data.js.")

    lines = []
    for s in stories:
        slug = s.get("book", "")
        if "_raw" in s and slug not in dirty_slugs:
            lines.append(s["_raw"])
        else:
            clean = {k: v for k, v in s.items() if not k.startswith("_")}
            lines.append(_format_illustrated_entry(clean))

    body = newline + newline.join(lines) if lines else ""
    new_text = text[:m_ill.start(2)] + body + text[m_ill.end(2):]
    with open(DATA_FILE, "w", encoding="utf-8", newline="") as f:
        f.write(new_text)


def update_js_title(js_path: Path, var_prefix: str, new_title: str):
    """Atualiza o campo 'title' em <slug>.js ou <slug>.imagens.js."""
    if not js_path.is_file():
        return
    data = export_books.load_js(js_path)
    data["title"] = new_title
    js = f"{var_prefix} = " + json.dumps(data, ensure_ascii=False, indent=1) + ";\n"
    js_path.write_text(js, encoding="utf-8")


# ---------- Servidor local embutido (para testar no browser) ----------

class _PreviewHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, format, *args):
        pass

    def end_headers(self):
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        super().end_headers()


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            return True
    except OSError:
        return False


# ---------- Diálogo de progresso em segundo plano ----------

class TaskProgressDialog(tk.Toplevel):
    """Executa uma tarefa demorada em thread separada sem bloquear a janela."""

    def __init__(self, parent, title: str, initial_msg: str, worker):
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", lambda: None)  # impede fechar a meio

        self.done = False
        self.ok = False
        self.result = None
        self.error = None
        self._msg_lock = threading.Lock()
        self._pending_msg = initial_msg

        frame = ttk.Frame(self, padding=20)
        frame.pack(fill="both", expand=True)
        self.label = ttk.Label(frame, text=initial_msg, font=("Segoe UI", 10), width=52)
        self.label.pack(anchor="w", pady=(0, 12))
        self.bar = ttk.Progressbar(frame, mode="indeterminate", length=380)
        self.bar.pack(fill="x")
        self.bar.start(12)

        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(20, x)}+{max(20, y)}")

        def set_msg(text: str):
            with self._msg_lock:
                self._pending_msg = text

        def runner():
            try:
                self.result = worker(set_msg)
                self.ok = True
            except Exception as err:
                self.error = err
                self.ok = False
            finally:
                self.done = True

        threading.Thread(target=runner, daemon=True).start()
        self.after(60, self._poll)

    def _poll(self):
        with self._msg_lock:
            msg = self._pending_msg
        self.label.configure(text=msg)
        if self.done:
            self.bar.stop()
            self.destroy()
        else:
            self.after(60, self._poll)


def run_with_progress(parent, title: str, initial_msg: str, worker):
    dlg = TaskProgressDialog(parent, title, initial_msg, worker)
    parent.wait_window(dlg)
    return dlg.ok, dlg.result, dlg.error


# ---------- Diálogo 1: Publicar / Testar história nova ----------

class NewStoryDialog(tk.Toplevel):
    def __init__(self, parent, existing_slugs: set[str]):
        super().__init__(parent)
        self.existing_slugs = existing_slugs
        self.result = None  # dict com os campos + "test": bool

        self.title("Publicar história nova")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        frame = ttk.Frame(self, padding=18)
        frame.grid(sticky="nsew")
        frame.columnconfigure(1, weight=1)

        # Barra de carregamento de Modelo (.txt)
        top = ttk.Frame(frame)
        top.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 12))
        ttk.Button(top, text="📄 Carregar Modelo (.txt)...", command=self._load_modelo).pack(side="left")
        self.modelo_lbl = ttk.Label(
            top,
            text="Opcional: carrega o .txt e deteta automaticamente os ficheiros na mesma pasta.",
            foreground="#666",
            font=("Segoe UI", 8),
        )
        self.modelo_lbl.pack(side="left", padx=(10, 0))

        ttk.Separator(frame, orient="horizontal").grid(row=1, column=0, columnspan=3, sticky="ew", pady=(0, 10))

        # Campos de texto
        self.title_var = tk.StringVar()
        self.age_var = tk.StringVar(value="4 a 9")
        self.blurb_var = tk.StringVar()
        self.state_var = tk.StringVar(value="publicar")
        self.featured_var = tk.BooleanVar(value=False)
        self.answers_var = tk.StringVar()

        self.files = {"texto": None, "capa": None, "quiz": None, "imagens": None}
        self.file_vars = {k: tk.StringVar(value="(nenhum)") for k in self.files}

        r = 2
        ttk.Label(frame, text="Título:", font=("Segoe UI", 9, "bold")).grid(row=r, column=0, sticky="w", pady=4, padx=(0, 10))
        self.title_entry = ttk.Entry(frame, textvariable=self.title_var, width=48)
        self.title_entry.grid(row=r, column=1, columnspan=2, sticky="ew", pady=4)
        r += 1

        self.slug_lbl = ttk.Label(frame, text="", font=("Consolas", 8), foreground="#666")
        self.slug_lbl.grid(row=r, column=1, columnspan=2, sticky="w", pady=(0, 4))
        r += 1

        ttk.Label(frame, text="Idade:", font=("Segoe UI", 9, "bold")).grid(row=r, column=0, sticky="w", pady=4, padx=(0, 10))
        age_row = ttk.Frame(frame)
        age_row.grid(row=r, column=1, columnspan=2, sticky="ew", pady=4)
        ttk.Entry(age_row, textvariable=self.age_var, width=14).pack(side="left")
        ttk.Label(age_row, text="Estado:", font=("Segoe UI", 9, "bold")).pack(side="left", padx=(18, 6))
        ttk.Combobox(age_row, textvariable=self.state_var, values=("publicar", "rascunho"), state="readonly", width=12).pack(side="left")
        ttk.Checkbutton(age_row, text="Destaque na página inicial", variable=self.featured_var).pack(side="left", padx=(18, 0))
        r += 1

        ttk.Label(frame, text="Frase:", font=("Segoe UI", 9, "bold")).grid(row=r, column=0, sticky="w", pady=4, padx=(0, 10))
        ttk.Entry(frame, textvariable=self.blurb_var, width=48).grid(row=r, column=1, columnspan=2, sticky="ew", pady=4)
        r += 1

        ttk.Separator(frame, orient="horizontal").grid(row=r, column=0, columnspan=3, sticky="ew", pady=10)
        r += 1

        # Seletores de ficheiros
        file_specs = [
            ("texto", "Texto (.pdf) *:", [("PDF", "*.pdf")]),
            ("capa", "Capa (imagem):", [("Imagens", "*.png *.jpg *.jpeg *.webp")]),
            ("quiz", "Quiz (.pdf):", [("PDF", "*.pdf")]),
        ]
        for key, label, ftypes in file_specs:
            r = self._add_file_row(frame, r, key, label, ftypes)

        # Perguntas detetadas + Respostas do Quiz
        self.quiz_info_lbl = ttk.Label(frame, text="", font=("Segoe UI", 8), foreground="#555")
        self.quiz_info_lbl.grid(row=r, column=1, columnspan=2, sticky="w", pady=(0, 2))
        r += 1

        ttk.Label(frame, text="Respostas do Quiz:", font=("Segoe UI", 9, "bold")).grid(row=r, column=0, sticky="w", pady=4, padx=(0, 10))
        ttk.Entry(frame, textvariable=self.answers_var, width=48).grid(row=r, column=1, columnspan=2, sticky="ew", pady=4)
        r += 1

        r = self._add_file_row(frame, r, "imagens", "Imagens (.pdf):", [("PDF", "*.pdf")])

        ttk.Label(
            frame,
            text="* Apenas o Texto (.pdf) é obrigatório. Sem Capa, usa-se a primeira ilustração da história.",
            font=("Segoe UI", 8),
            foreground="#666",
        ).grid(row=r, column=0, columnspan=3, sticky="w", pady=(8, 0))
        r += 1

        # Botões finais
        btns = ttk.Frame(frame)
        btns.grid(row=r, column=0, columnspan=3, sticky="ew", pady=(16, 0))
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(btns, text="✓ Publicar no site", command=lambda: self._submit(test=False)).pack(side="right", padx=(8, 0))
        ttk.Button(btns, text="👁 Pré-visualizar (teste)", command=lambda: self._submit(test=True)).pack(side="right")

        self.title_var.trace_add("write", lambda *_: self._update_slug())
        self._update_slug()
        self.bind("<Escape>", lambda e: self.destroy())
        self.title_entry.focus_set()

        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(20, x)}+{max(20, y)}")

    def _add_file_row(self, parent, row, key, label, ftypes):
        ttk.Label(parent, text=label, font=("Segoe UI", 9, "bold")).grid(row=row, column=0, sticky="w", pady=4, padx=(0, 10))
        ttk.Label(parent, textvariable=self.file_vars[key], width=36, foreground="#333").grid(row=row, column=1, sticky="ew", pady=4)
        bf = ttk.Frame(parent)
        bf.grid(row=row, column=2, sticky="e", pady=4, padx=(8, 0))
        ttk.Button(bf, text="Escolher...", width=10, command=lambda k=key, ft=ftypes: self._pick_file(k, ft)).pack(side="left")
        ttk.Button(bf, text="✕", width=3, command=lambda k=key: self._clear_file(k)).pack(side="left", padx=(4, 0))
        return row + 1

    def _set_file(self, key: str, path: Path | None):
        self.files[key] = path
        self.file_vars[key].set(path.name if path else "(nenhum)")
        if key == "quiz":
            self._inspect_quiz(path)

    def _inspect_quiz(self, path: Path | None):
        if not path:
            self.quiz_info_lbl.configure(text="", foreground="#555")
            return
        try:
            qs = pdf_to_quiz.parse(path)
            if qs:
                self.quiz_info_lbl.configure(
                    text=f"✓ {len(qs)} perguntas detetadas neste PDF — indica {len(qs)} letras em Respostas.",
                    foreground="#1b7a3d",
                )
            else:
                self.quiz_info_lbl.configure(text="⚠ Não encontrei perguntas neste PDF.", foreground="#b42318")
        except Exception as err:
            self.quiz_info_lbl.configure(text=f"⚠ Erro ao ler PDF do quiz: {err}", foreground="#b42318")

    def _pick_file(self, key: str, ftypes):
        chosen = filedialog.askopenfilename(parent=self, title=f"Escolher {key}", filetypes=[*ftypes, ("Todos", "*.*")])
        if chosen:
            self._set_file(key, Path(chosen))

    def _clear_file(self, key: str):
        self._set_file(key, None)

    def _load_modelo(self):
        chosen = filedialog.askopenfilename(
            parent=self,
            title="Escolher ficheiro Modelo (.txt)",
            filetypes=[("Ficheiro de texto", "*.txt"), ("Todos", "*.*")],
        )
        if not chosen:
            return

        txt_path = Path(chosen)
        try:
            details = add_story.read_details(txt_path)
        except Exception as err:
            messagebox.showerror("Erro ao ler .txt", str(err), parent=self)
            return

        if details.get("titulo"):
            self.title_var.set(details["titulo"])
        if details.get("idade"):
            self.age_var.set(details["idade"])
        if details.get("frase"):
            self.blurb_var.set(details["frase"])
        if details.get("respostas"):
            self.answers_var.set(details["respostas"])

        estado = normalise(details.get("estado", ""))
        if estado in ("publicar", "rascunho"):
            self.state_var.set(estado)
        destaque = normalise(details.get("destaque", ""))
        if destaque in ("sim", "nao"):
            self.featured_var.set(destaque == "sim")

        # Procura automaticamente os ficheiros indicados na mesma pasta do .txt
        folder_files = [p for p in txt_path.parent.iterdir() if p.is_file() and p != txt_path]
        wanted = [
            ("texto", add_story.PDF_EXT),
            ("capa", add_story.IMAGE_EXT),
            ("quiz", add_story.PDF_EXT),
            ("imagens", add_story.PDF_EXT),
        ]
        missing = []
        for key, kinds in wanted:
            name = details.get(key, "").strip().strip('"“”').replace("\\", "/").split("/")[-1].strip()
            path = None
            try:
                if name:
                    path = add_story.find_file(name, folder_files, kinds)
                    if path is None:
                        missing.append(f"{key}: {name}")
                elif key == "texto":
                    path = add_story.find_file(txt_path.stem + ".pdf", folder_files, kinds)
            except ValueError as err:
                missing.append(f"{key}: {err}")
            self._set_file(key, path)

        self.modelo_lbl.configure(text=f"Modelo carregado: {txt_path.name}", foreground="#1b7a3d")
        if missing:
            messagebox.showwarning(
                "Alguns ficheiros não foram encontrados",
                "Os dados do .txt foram carregados, mas não encontrei estes ficheiros na mesma pasta:\n\n• "
                + "\n• ".join(missing)
                + "\n\nPodes escolhê-los manualmente nos botões ao lado.",
                parent=self,
            )

    def _update_slug(self):
        title = self.title_var.get().strip()
        if not title:
            self.slug_lbl.configure(text="", foreground="#666")
            return
        slug = slugify(title)
        if slug in self.existing_slugs:
            self.slug_lbl.configure(
                text=f"⚠ Já existe uma história com o identificador '{slug}'.",
                foreground="#b42318",
            )
        else:
            self.slug_lbl.configure(text=f"Identificador: {slug}", foreground="#666")

    def _submit(self, *, test: bool):
        title = self.title_var.get().strip()
        blurb = self.blurb_var.get().strip()
        age_str = self.age_var.get().strip()

        if not title:
            messagebox.showwarning("Falta o título", "Indica o título da história.", parent=self)
            return
        if '"' in title:
            messagebox.showwarning("Aspas não permitidas", 'O título não pode conter aspas (").', parent=self)
            return
        if not blurb:
            messagebox.showwarning("Falta a frase", "Indica a frase curta da história.", parent=self)
            return

        try:
            age = add_story.parse_age(age_str)
        except ValueError as err:
            messagebox.showwarning("Idade inválida", str(err), parent=self)
            return

        slug = slugify(title)
        if not slug:
            messagebox.showwarning("Título inválido", "O título tem de conter letras ou números.", parent=self)
            return
        if slug in self.existing_slugs:
            messagebox.showwarning(
                "História já existe",
                f"Já existe uma história publicada com o identificador '{slug}'.\n"
                'Para alterar os ficheiros dela, usa o botão "Substituir ficheiro".',
                parent=self,
            )
            return

        if not self.files["texto"] or not self.files["texto"].is_file():
            messagebox.showwarning("Falta o Texto", "Escolhe o ficheiro PDF do texto da história.", parent=self)
            return

        answers = None
        if self.files["quiz"]:
            try:
                answers = add_story.parse_answers(self.answers_var.get())
                # Valida já o quiz antes de fechar a janela
                pdf_to_quiz.build(self.files["quiz"], slug, answers)
            except Exception as err:
                messagebox.showerror("Problema no Quiz / Respostas", str(err), parent=self)
                return

        self.result = {
            "title": title,
            "slug": slug,
            "blurb": blurb,
            "age": age,
            "draft": True if test else (self.state_var.get() == "rascunho"),
            "featured": self.featured_var.get(),
            "texto": self.files["texto"],
            "capa": self.files["capa"],
            "quiz": self.files["quiz"],
            "answers": answers,
            "imagens": self.files["imagens"],
            "test": test,
        }
        self.destroy()


# ---------- Diálogo 2: Substituir ficheiros de história publicada ----------

class ReplaceFilesDialog(tk.Toplevel):
    def __init__(self, parent, story: dict):
        super().__init__(parent)
        self.story = story
        self.slug = story["book"]
        self.result = None

        self.title(f'Substituir ficheiro — {story["title"]}')
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        frame = ttk.Frame(self, padding=18)
        frame.grid(sticky="nsew")
        frame.columnconfigure(1, weight=1)

        ttk.Label(
            frame,
            text=f'Escolhe o(s) novo(s) ficheiro(s) para substituir em "{story["title"]}".\n'
                 "Os campos que deixares em branco mantêm-se como estão.",
            font=("Segoe UI", 9),
            foreground="#444",
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 12))

        self.files = {"texto": None, "capa": None, "quiz": None, "imagens": None}
        self.file_vars = {k: tk.StringVar(value="(manter atual)") for k in self.files}
        self.answers_var = tk.StringVar()

        r = 1
        r = self._add_row(frame, r, "texto", "Novo Texto (.pdf):", [("PDF", "*.pdf")])
        r = self._add_row(frame, r, "capa", "Nova Capa (imagem):", [("Imagens", "*.png *.jpg *.jpeg *.webp")])
        r = self._add_row(frame, r, "quiz", "Novo Quiz (.pdf):", [("PDF", "*.pdf")])

        self.quiz_info_lbl = ttk.Label(frame, text="", font=("Segoe UI", 8), foreground="#555")
        self.quiz_info_lbl.grid(row=r, column=1, columnspan=2, sticky="w", pady=(0, 2))
        r += 1

        ttk.Label(frame, text="Respostas do novo Quiz:", font=("Segoe UI", 9, "bold")).grid(
            row=r, column=0, sticky="w", pady=4, padx=(0, 10)
        )
        ttk.Entry(frame, textvariable=self.answers_var, width=44).grid(row=r, column=1, columnspan=2, sticky="ew", pady=4)
        r += 1

        r = self._add_row(frame, r, "imagens", "Novas Imagens (.pdf):", [("PDF", "*.pdf")])

        btns = ttk.Frame(frame)
        btns.grid(row=r, column=0, columnspan=3, sticky="e", pady=(16, 0))
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(btns, text="Aplicar substituições", command=self._submit).pack(side="right")

        self.bind("<Escape>", lambda e: self.destroy())

        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(20, x)}+{max(20, y)}")

    def _add_row(self, parent, row, key, label, ftypes):
        ttk.Label(parent, text=label, font=("Segoe UI", 9, "bold")).grid(row=row, column=0, sticky="w", pady=4, padx=(0, 10))
        ttk.Label(parent, textvariable=self.file_vars[key], width=36, foreground="#333").grid(row=row, column=1, sticky="ew", pady=4)
        bf = ttk.Frame(parent)
        bf.grid(row=row, column=2, sticky="e", pady=4, padx=(8, 0))
        ttk.Button(bf, text="Escolher...", width=10, command=lambda k=key, ft=ftypes: self._pick(k, ft)).pack(side="left")
        ttk.Button(bf, text="✕", width=3, command=lambda k=key: self._clear(k)).pack(side="left", padx=(4, 0))
        return row + 1

    def _pick(self, key: str, ftypes):
        chosen = filedialog.askopenfilename(parent=self, title=f"Escolher novo ficheiro ({key})", filetypes=[*ftypes, ("Todos", "*.*")])
        if not chosen:
            return
        p = Path(chosen)
        self.files[key] = p
        self.file_vars[key].set(p.name)
        if key == "quiz":
            try:
                qs = pdf_to_quiz.parse(p)
                if qs:
                    self.quiz_info_lbl.configure(
                        text=f"✓ {len(qs)} perguntas detetadas — indica {len(qs)} letras nas Respostas.",
                        foreground="#1b7a3d",
                    )
                else:
                    self.quiz_info_lbl.configure(text="⚠ Não encontrei perguntas neste PDF.", foreground="#b42318")
            except Exception as err:
                self.quiz_info_lbl.configure(text=f"⚠ Erro ao ler PDF: {err}", foreground="#b42318")

    def _clear(self, key: str):
        self.files[key] = None
        self.file_vars[key].set("(manter atual)")
        if key == "quiz":
            self.quiz_info_lbl.configure(text="")

    def _submit(self):
        chosen = [k for k, v in self.files.items() if v is not None]
        if not chosen:
            messagebox.showinfo("Nada escolhido", "Escolhe pelo menos um ficheiro para substituir.", parent=self)
            return

        answers = None
        if self.files["quiz"]:
            try:
                answers = add_story.parse_answers(self.answers_var.get())
                pdf_to_quiz.build(self.files["quiz"], self.slug, answers)
            except Exception as err:
                messagebox.showerror("Problema no Quiz / Respostas", str(err), parent=self)
                return

        labels = {"texto": "Texto (e regenerar EPUB/PDF)", "capa": "Capa (e regenerar EPUB/PDF)",
                  "quiz": "Quiz", "imagens": "História em Imagens"}
        summary = "\n".join(f"• {labels[k]}: {self.files[k].name}" for k in chosen)
        if not messagebox.askyesno(
            "Confirmar substituição",
            f'Substituir os seguintes ficheiros em "{self.story["title"]}"?\n\n{summary}',
            parent=self,
        ):
            return

        self.result = {**self.files, "answers": answers}
        self.destroy()


# ---------- Diálogo 3: Editar detalhes da história ----------

class EditDetailsDialog(tk.Toplevel):
    def __init__(self, parent, story: dict):
        super().__init__(parent)
        self.result = None
        self.title(f'Editar detalhes — {story["title"]}')
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        frame = ttk.Frame(self, padding=18)
        frame.grid(sticky="nsew")
        frame.columnconfigure(1, weight=1)

        age = story.get("age", [4, 9])
        age_str = f"{age[0]}" if age[0] == age[1] else f"{age[0]} a {age[1]}"

        self.title_var = tk.StringVar(value=story.get("title", ""))
        self.age_var = tk.StringVar(value=age_str)
        self.blurb_var = tk.StringVar(value=story.get("blurb", ""))
        self.state_var = tk.StringVar(value="rascunho" if story.get("draft") else "publicar")
        self.featured_var = tk.BooleanVar(value=bool(story.get("featured")))

        ttk.Label(frame, text="Título:", font=("Segoe UI", 9, "bold")).grid(row=0, column=0, sticky="w", pady=4, padx=(0, 10))
        ttk.Entry(frame, textvariable=self.title_var, width=46).grid(row=0, column=1, sticky="ew", pady=4)

        ttk.Label(frame, text="Idade:", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=4, padx=(0, 10))
        ttk.Entry(frame, textvariable=self.age_var, width=16).grid(row=1, column=1, sticky="w", pady=4)

        ttk.Label(frame, text="Frase:", font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="w", pady=4, padx=(0, 10))
        ttk.Entry(frame, textvariable=self.blurb_var, width=46).grid(row=2, column=1, sticky="ew", pady=4)

        ttk.Label(frame, text="Estado:", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="w", pady=4, padx=(0, 10))
        ttk.Combobox(frame, textvariable=self.state_var, values=("publicar", "rascunho"), state="readonly", width=14).grid(row=3, column=1, sticky="w", pady=4)

        ttk.Checkbutton(frame, text="Destaque na página inicial", variable=self.featured_var).grid(row=4, column=1, sticky="w", pady=(6, 4))

        btns = ttk.Frame(frame)
        btns.grid(row=5, column=0, columnspan=2, sticky="e", pady=(14, 0))
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(btns, text="Guardar alterações", command=self._submit).pack(side="right")

        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self._submit())

        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(20, x)}+{max(20, y)}")

    def _submit(self):
        title = self.title_var.get().strip()
        blurb = self.blurb_var.get().strip()
        if not title or '"' in title:
            messagebox.showwarning("Título inválido", 'Indica um título válido (sem aspas ").', parent=self)
            return
        if not blurb:
            messagebox.showwarning("Falta a frase", "Indica a frase curta da história.", parent=self)
            return
        try:
            age = add_story.parse_age(self.age_var.get())
        except ValueError as err:
            messagebox.showwarning("Idade inválida", str(err), parent=self)
            return

        self.result = {
            "title": title,
            "age": [age[0], age[1]],
            "blurb": blurb,
            "draft": self.state_var.get() == "rascunho",
            "featured": self.featured_var.get(),
        }
        self.destroy()


# ---------- Janela principal ----------

class StoryManagerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Gerir Histórias — Conta-me Uma História")
        self.geometry("980x580")
        self.minsize(840, 480)

        self.stories: list[dict] = []
        self.audio_titles: set[str] = set()
        self.preview_server = None
        self.preview_port = None

        self._setup_style()
        self._build_ui()
        self.reload_data()

    def _setup_style(self):
        style = ttk.Style(self)
        for theme in ("vista", "xpnative", "clam"):
            if theme in style.theme_names():
                style.theme_use(theme)
                break
        style.configure("Title.TLabel", font=("Segoe UI", 14, "bold"))
        style.configure("Sub.TLabel", font=("Segoe UI", 9), foreground="#555")
        style.configure("Treeview", rowheight=28, font=("Segoe UI", 10))
        style.configure("Treeview.Heading", font=("Segoe UI", 9, "bold"))

    def _build_ui(self):
        main = ttk.Frame(self, padding=16)
        main.pack(fill="both", expand=True)

        # Cabeçalho
        header = ttk.Frame(main)
        header.pack(fill="x", pady=(0, 10))
        ttk.Label(header, text="Histórias ilustradas — Conta-me Uma História", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="Publica histórias novas, substitui Texto, Capa, Quiz ou Imagens, ou remove histórias. "
                 "Quando estiver pronto, faz commit e push no GitHub Desktop.",
            style="Sub.TLabel",
        ).pack(anchor="w", pady=(2, 0))

        # Faixa de pré-visualização ativa (aparece só quando há rascunho de teste em /previa/)
        self.test_bar = ttk.Frame(main)
        self.test_lbl = ttk.Label(self.test_bar, text="", foreground="#9a5b00", font=("Segoe UI", 9, "bold"))
        self.test_lbl.pack(side="left")
        ttk.Button(self.test_bar, text="Limpar pré-visualização", command=self.on_clean_test).pack(side="right")

        # Botões principais
        actions = ttk.Frame(main)
        actions.pack(fill="x", pady=(0, 10))

        ttk.Button(actions, text="＋ Publicar história nova", command=self.on_new_story).pack(side="left", padx=(0, 8))
        self.btn_replace = ttk.Button(actions, text="↻ Substituir ficheiro", command=self.on_replace_files, state="disabled")
        self.btn_replace.pack(side="left", padx=(0, 8))
        self.btn_edit = ttk.Button(actions, text="✎ Editar detalhes", command=self.on_edit_details, state="disabled")
        self.btn_edit.pack(side="left", padx=(0, 8))
        self.btn_delete = ttk.Button(actions, text="✕ Remover história", command=self.on_delete_story, state="disabled")
        self.btn_delete.pack(side="left")

        ttk.Button(actions, text="🌐 Testar no site", command=self.on_preview).pack(side="right")

        # Tabela de histórias
        table_wrap = ttk.Frame(main)
        table_wrap.pack(fill="both", expand=True)

        cols = ("title", "status", "age", "capa", "quiz", "imagens", "downloads")
        self.tree = ttk.Treeview(table_wrap, columns=cols, show="headings", selectmode="browse")
        self.tree.heading("title", text="Título")
        self.tree.heading("status", text="Estado")
        self.tree.heading("age", text="Idade")
        self.tree.heading("capa", text="Capa")
        self.tree.heading("quiz", text="Quiz")
        self.tree.heading("imagens", text="Imagens")
        self.tree.heading("downloads", text="EPUB / PDF")

        self.tree.column("title", width=290, anchor="w")
        self.tree.column("status", width=115, anchor="center")
        self.tree.column("age", width=70, anchor="center")
        self.tree.column("capa", width=95, anchor="center")
        self.tree.column("quiz", width=85, anchor="center")
        self.tree.column("imagens", width=90, anchor="center")
        self.tree.column("downloads", width=90, anchor="center")

        vsb = ttk.Scrollbar(table_wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", lambda e: self.on_replace_files() if self._selected_index() is not None else None)

        # Barra de estado
        footer = ttk.Frame(main)
        footer.pack(fill="x", pady=(10, 0))
        self.status_var = tk.StringVar(value="")
        self.status_label = ttk.Label(footer, textvariable=self.status_var, font=("Segoe UI", 9))
        self.status_label.pack(side="left")

        self.count_var = tk.StringVar(value="")
        ttk.Label(footer, textvariable=self.count_var, style="Sub.TLabel").pack(side="right")

    def set_status(self, text: str, ok: bool = True):
        self.status_var.set(text)
        self.status_label.configure(foreground="#1b7a3d" if ok else "#b42318")

    def _refresh_test_banner(self):
        slugs = add_story.read_test_slugs()
        if slugs:
            self.test_lbl.configure(text=f"Pré-visualização ativa em /previa/: {', '.join(slugs)}")
            self.test_bar.pack(fill="x", pady=(0, 8), before=self.tree.master.master.winfo_children()[2])
        else:
            self.test_bar.pack_forget()

    def reload_data(self, select_slug: str | None = None):
        self.stories, self.audio_titles = read_stories_and_audios()
        self.tree.delete(*self.tree.get_children())

        ordered = sorted(enumerate(self.stories), key=lambda pair: normalise(pair[1]["title"]))
        target_iid = None

        for idx, s in ordered:
            slug = s.get("book", "")
            age = s.get("age", [])
            age_txt = f"{age[0]}–{age[1]}" if len(age) == 2 else ""

            if s.get("draft"):
                st_txt = "Rascunho ★" if s.get("featured") else "Rascunho"
            else:
                st_txt = "★ Destaque" if s.get("featured") else "Publicada"

            # Verifica ficheiros existentes em disco
            cover_rel = s.get("cover", "")
            cover_ok = (ROOT / cover_rel).is_file() if cover_rel else False
            capa_txt = Path(cover_rel).name if cover_ok else "Falta"

            quiz_ok = (BOOKS_DIR / f"{slug}.quiz.js").is_file()
            imgs_ok = (BOOKS_DIR / f"{slug}.imagens.js").is_file()
            dl_ok = (DOWNLOADS_DIR / f"{slug}.epub").is_file() and (DOWNLOADS_DIR / f"{slug}.pdf").is_file()

            iid = str(idx)
            self.tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    s["title"],
                    st_txt,
                    age_txt,
                    capa_txt,
                    "Sim" if quiz_ok else "Não",
                    "Sim" if imgs_ok else "Não",
                    "OK" if dl_ok else "Falta",
                ),
            )
            if select_slug and slug == select_slug:
                target_iid = iid

        if target_iid:
            self.tree.selection_set(target_iid)
            self.tree.see(target_iid)
        self._on_select()
        self._refresh_test_banner()
        n = len(self.stories)
        self.count_var.set(f"{n} história" if n == 1 else f"{n} histórias")

    def _selected_index(self) -> int | None:
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def _on_select(self, *_):
        state = "normal" if self._selected_index() is not None else "disabled"
        self.btn_replace.configure(state=state)
        self.btn_edit.configure(state=state)
        self.btn_delete.configure(state=state)

    # ---------- Ação 1: Publicar / Pré-visualizar história nova ----------

    def on_new_story(self):
        existing_slugs = {s.get("book", "") for s in self.stories}
        dlg = NewStoryDialog(self, existing_slugs)
        self.wait_window(dlg)
        if not dlg.result:
            return

        cfg = dlg.result
        slug = cfg["slug"]
        title = cfg["title"]
        is_test = cfg["test"]

        def worker(set_msg):
            add_story.cleanup_test()
            data_before = DATA_FILE.read_text(encoding="utf-8")
            try:
                quiz_obj = None
                if cfg["quiz"]:
                    set_msg("A validar e construir o questionário...")
                    quiz_obj = pdf_to_quiz.build(cfg["quiz"], slug, cfg["answers"])

                set_msg("A converter o PDF do texto para livro...")
                pdf_to_book.main(str(cfg["texto"]), slug, title)

                set_msg("A preparar a capa...")
                add_story.make_capa(slug, cfg["capa"])

                if quiz_obj:
                    set_msg("A guardar o questionário...")
                    pdf_to_quiz.save(quiz_obj)

                if cfg["imagens"]:
                    set_msg("A extrair as ilustrações de 'Em imagens'...")
                    dst_pdf = BOOKS_DIR / slug / "imagens.pdf"
                    if cfg["imagens"].resolve() != dst_pdf.resolve():
                        shutil.copy2(cfg["imagens"], dst_pdf)
                    pdf_to_imagens.main(str(dst_pdf), slug, title)

                entry = add_story.story_entry(
                    title, slug, cfg["blurb"], cfg["age"],
                    cfg["draft"], cfg["featured"],
                    quiz=bool(quiz_obj), pictures=bool(cfg["imagens"]),
                )

                if is_test:
                    add_story.write_test_file([(slug, entry)])
                else:
                    set_msg("A atualizar assets/data.js...")
                    if cfg["featured"]:
                        add_story.unfeature_all()
                    add_story.add_entry(entry, slug)

                set_msg("A gerar EPUB e PDF para descarregar (pode demorar alguns segundos)...")
                export_books.main([slug])
            except Exception:
                add_story.undo(slug, data_before)
                if is_test:
                    add_story.cleanup_test()
                raise

        ok, _, err = run_with_progress(
            self,
            "A pré-visualizar história" if is_test else "A publicar história",
            f'A iniciar conversão de "{title}"...',
            worker,
        )
        if not ok:
            messagebox.showerror("Erro ao publicar", f'Não foi possível processar "{title}":\n\n{err}', parent=self)
            return

        if is_test:
            self.reload_data()
            self.set_status(f'✓ Pré-visualização de "{title}" pronta em /previa/.')
            self.on_preview(open_previa=True)
        else:
            self.reload_data(select_slug=slug)
            self.set_status(f'✓ "{title}" publicada com sucesso!')

    # ---------- Ação 2: Substituir ficheiro(s) ----------

    def on_replace_files(self):
        idx = self._selected_index()
        if idx is None:
            return
        story = self.stories[idx]
        slug = story["book"]
        title = story["title"]

        dlg = ReplaceFilesDialog(self, story)
        self.wait_window(dlg)
        if not dlg.result:
            return

        rep = dlg.result

        def worker(set_msg):
            data_before = DATA_FILE.read_text(encoding="utf-8")
            needs_export = False
            dirty = set()
            try:
                if rep["texto"]:
                    set_msg("A converter o novo PDF do texto...")
                    pdf_to_book.main(str(rep["texto"]), slug, title)
                    needs_export = True

                if rep["capa"]:
                    set_msg("A processar a nova capa...")
                    add_story.make_capa(slug, rep["capa"])
                    old_png = BOOKS_DIR / slug / "capa.png"
                    if old_png.exists():
                        old_png.unlink()
                    new_cover = f"assets/books/{slug}/capa.jpg"
                    if story.get("cover") != new_cover:
                        story["cover"] = new_cover
                        dirty.add(slug)
                    needs_export = True

                if rep["quiz"]:
                    set_msg("A atualizar o questionário...")
                    quiz_obj = pdf_to_quiz.build(rep["quiz"], slug, rep["answers"])
                    pdf_to_quiz.save(quiz_obj)
                    if not story.get("quiz"):
                        story["quiz"] = f"quiz.html?h={slug}"
                        dirty.add(slug)
                    if not story.get("quizPage"):
                        story["quizPage"] = True
                        dirty.add(slug)

                if rep["imagens"]:
                    set_msg("A extrair as novas imagens...")
                    dst_pdf = BOOKS_DIR / slug / "imagens.pdf"
                    dst_pdf.parent.mkdir(parents=True, exist_ok=True)
                    if rep["imagens"].resolve() != dst_pdf.resolve():
                        shutil.copy2(rep["imagens"], dst_pdf)
                    pdf_to_imagens.main(str(dst_pdf), slug, title)
                    new_pic = f"assets/books/{slug}/imagens.pdf"
                    if story.get("pictures") != new_pic:
                        story["pictures"] = new_pic
                        dirty.add(slug)

                if dirty:
                    set_msg("A atualizar assets/data.js...")
                    save_illustrated(self.stories, dirty)

                if needs_export:
                    set_msg("A regenerar EPUB e PDF para descarregar (pode demorar alguns segundos)...")
                    export_books.main([slug])
            except Exception:
                DATA_FILE.write_text(data_before, encoding="utf-8")
                raise

        ok, _, err = run_with_progress(
            self,
            "A substituir ficheiros",
            f'A atualizar "{title}"...',
            worker,
        )
        if not ok:
            messagebox.showerror("Erro ao substituir", f'Não foi possível substituir os ficheiros:\n\n{err}', parent=self)
            self.reload_data(select_slug=slug)
            return

        self.reload_data(select_slug=slug)
        self.set_status(f'✓ Ficheiros de "{title}" atualizados com sucesso!')

    # ---------- Ação 3: Editar detalhes ----------

    def on_edit_details(self):
        idx = self._selected_index()
        if idx is None:
            return
        story = self.stories[idx]
        slug = story["book"]

        dlg = EditDetailsDialog(self, story)
        self.wait_window(dlg)
        if not dlg.result:
            return

        res = dlg.result
        title_changed = res["title"] != story.get("title")
        age_changed = res["age"] != story.get("age")

        def worker(set_msg):
            data_before = DATA_FILE.read_text(encoding="utf-8")
            try:
                dirty = {slug}
                if res["featured"]:
                    for other in self.stories:
                        if other is not story and other.get("featured"):
                            other.pop("featured", None)
                            dirty.add(other["book"])
                    story["featured"] = True
                else:
                    story.pop("featured", None)

                if res["draft"]:
                    story["draft"] = True
                else:
                    story.pop("draft", None)

                story["title"] = res["title"]
                story["age"] = res["age"]
                story["blurb"] = res["blurb"]

                set_msg("A atualizar assets/data.js...")
                save_illustrated(self.stories, dirty)

                if title_changed:
                    set_msg("A atualizar o título nos ficheiros do livro...")
                    update_js_title(BOOKS_DIR / f"{slug}.js", "window.BOOK", res["title"])
                    update_js_title(BOOKS_DIR / f"{slug}.imagens.js", "window.PICTURES", res["title"])

                if title_changed or age_changed:
                    set_msg("A regenerar EPUB e PDF com os novos dados...")
                    export_books.main([slug])
            except Exception:
                DATA_FILE.write_text(data_before, encoding="utf-8")
                raise

        if title_changed or age_changed:
            ok, _, err = run_with_progress(self, "A guardar alterações", "A atualizar história...", worker)
        else:
            try:
                worker(lambda _: None)
                ok, err = True, None
            except Exception as e:
                ok, err = False, e

        if not ok:
            messagebox.showerror("Erro ao guardar", str(err), parent=self)
            self.reload_data(select_slug=slug)
            return

        self.reload_data(select_slug=slug)
        self.set_status(f'✓ Detalhes de "{res["title"]}" atualizados.')

    # ---------- Ação 4: Remover história completamente ----------

    def on_delete_story(self):
        idx = self._selected_index()
        if idx is None:
            return
        story = self.stories[idx]
        slug = story["book"]
        title = story["title"]

        audio_warn = ""
        if normalise(title) in self.audio_titles:
            audio_warn = (
                "\n\nNota: esta história também existe na página Ouvir (áudio). "
                "O áudio NÃO será apagado (passará a usar o logótipo da maçã no disco); "
                "se quiseres removê-lo também, usa o Gerir Áudios."
            )

        msg = (
            f'Tens a certeza que queres remover completamente "{title}"?\n\n'
            f"Isto vai apagar:\n"
            f"• A entrada em assets/data.js\n"
            f"• assets/books/{slug}.js, .quiz.js e .imagens.js\n"
            f"• A pasta assets/books/{slug}/ (páginas, capa e imagens)\n"
            f"• assets/downloads/{slug}.epub e {slug}.pdf"
            f"{audio_warn}\n\n"
            "Se mudares de ideias antes do commit, podes reverter tudo no GitHub Desktop."
        )
        if not messagebox.askyesno("Confirmar remoção completa", msg, icon="warning", default="no", parent=self):
            return

        try:
            self.stories.pop(idx)
            save_illustrated(self.stories, set())

            for suffix in (".js", ".quiz.js", ".imagens.js"):
                (BOOKS_DIR / f"{slug}{suffix}").unlink(missing_ok=True)

            story_dir = (BOOKS_DIR / slug).resolve()
            if BOOKS_DIR.resolve() in story_dir.parents and story_dir.exists():
                shutil.rmtree(story_dir)

            for ext in ("epub", "pdf"):
                (DOWNLOADS_DIR / f"{slug}.{ext}").unlink(missing_ok=True)
        except Exception as err:
            messagebox.showerror("Erro ao remover", f"Ocorreu um erro ao remover a história:\n{err}", parent=self)
            self.reload_data()
            return

        self.reload_data()
        self.set_status(f'✓ "{title}" removida completamente.')

    # ---------- Limpar pré-visualização e abrir browser ----------

    def on_clean_test(self):
        removed = add_story.cleanup_test()
        self.reload_data()
        if removed:
            self.set_status(f"✓ Pré-visualização limpa: {', '.join(removed)}.")
        else:
            self.set_status("Não havia pré-visualizações temporárias para limpar.")

    def on_preview(self, open_previa: bool = False):
        page = "previa/" if (open_previa or add_story.read_test_slugs()) else "ler.html"

        if self.preview_server is None and _port_open(8000):
            url = f"http://localhost:8000/{page}"
            webbrowser.open(url)
            self.set_status(f"Aberto em {url}.")
            return

        if self.preview_server is None:
            for port in (8000, 8001, 8080, 0):
                try:
                    self.preview_server = ThreadingHTTPServer(("127.0.0.1", port), _PreviewHandler)
                    self.preview_port = self.preview_server.server_address[1]
                    threading.Thread(target=self.preview_server.serve_forever, daemon=True).start()
                    break
                except OSError:
                    continue

        if self.preview_port:
            url = f"http://localhost:{self.preview_port}/{page}"
            webbrowser.open(url)
            self.set_status(f"Servidor local ativo enquanto esta janela estiver aberta ({url}).")
        else:
            messagebox.showerror("Erro", "Não foi possível iniciar o servidor local.", parent=self)


def main():
    try:
        app = StoryManagerApp()
        app.mainloop()
    except Exception:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Erro inesperado", traceback.format_exc())
        sys.exit(1)


if __name__ == "__main__":
    main()