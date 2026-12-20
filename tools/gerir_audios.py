#!/usr/bin/env python3
"""Gestor gráfico de áudio-histórias da página Ouvir (Conta-me Uma História).

Permite acrescentar, substituir, editar e apagar áudios (.mp3) em assets/audio/
mantendo assets/data.js sempre sincronizado e no formato exato do site.
"""

from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import os
import re
import shutil
import socket
import struct
import sys
import threading
import traceback
import unicodedata
import webbrowser
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "assets" / "data.js"
AUDIO_DIR = ROOT / "assets" / "audio"

# ---------- Normalização e slugs (iguais aos de add_story.py) ----------

def normalise(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower().strip()


def slugify(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", normalise(title)).strip("-")


# ---------- Cálculo automático da duração de ficheiros MP3 (sem dependências) ----------

_BITRATES_V1_L1 = [0, 32, 64, 96, 128, 160, 192, 224, 256, 288, 320, 352, 384, 416, 448, 0]
_BITRATES_V1_L2 = [0, 32, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 384, 0]
_BITRATES_V1_L3 = [0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0]
_BITRATES_V2_L1 = [0, 32, 48, 56, 64, 80, 96, 112, 128, 144, 160, 176, 192, 224, 256, 0]
_BITRATES_V2_L23 = [0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0]
_SAMPLE_RATES = {
    3: (44100, 48000, 32000),  # MPEG 1
    2: (22050, 24000, 16000),  # MPEG 2
    0: (11025, 12000, 8000),   # MPEG 2.5
}


def _parse_mp3_header(data: bytes, pos: int):
    if pos + 4 > len(data):
        return None
    b0, b1, b2, b3 = data[pos], data[pos + 1], data[pos + 2], data[pos + 3]
    if b0 != 0xFF or (b1 & 0xE0) != 0xE0:
        return None

    ver_id = (b1 >> 3) & 0x03
    layer_id = (b1 >> 1) & 0x03
    br_idx = (b2 >> 4) & 0x0F
    sr_idx = (b2 >> 2) & 0x03
    padding = (b2 >> 1) & 0x01
    chan_mode = (b3 >> 6) & 0x03

    if ver_id == 1 or layer_id == 0 or br_idx in (0, 15) or sr_idx == 3:
        return None

    if ver_id == 3:
        bitrate = (_BITRATES_V1_L3, _BITRATES_V1_L2, _BITRATES_V1_L1)[layer_id - 1][br_idx]
    else:
        bitrate = _BITRATES_V2_L1[br_idx] if layer_id == 3 else _BITRATES_V2_L23[br_idx]

    if bitrate == 0:
        return None

    sample_rate = _SAMPLE_RATES[ver_id][sr_idx]
    if layer_id == 3:
        samples = 384
        frame_len = (12 * bitrate * 1000 // sample_rate + padding) * 4
    elif layer_id == 2:
        samples = 1152
        frame_len = 144 * bitrate * 1000 // sample_rate + padding
    else:
        samples = 1152 if ver_id == 3 else 576
        frame_len = (144 if ver_id == 3 else 72) * bitrate * 1000 // sample_rate + padding

    if frame_len < 4:
        return None

    return frame_len, sample_rate, samples, ver_id, layer_id, chan_mode


def mp3_duration_seconds(path: Path):
    """Lê a duração exata de um ficheiro .mp3 (CBR ou VBR) em segundos."""
    data = path.read_bytes()
    size = len(data)
    pos = 0

    # Salta uma ou mais etiquetas ID3v2 no início do ficheiro (incluindo capas embutidas).
    while pos + 10 <= size and data[pos:pos + 3] == b"ID3":
        flags = data[pos + 5]
        tag_size = (
            ((data[pos + 6] & 0x7F) << 21)
            | ((data[pos + 7] & 0x7F) << 14)
            | ((data[pos + 8] & 0x7F) << 7)
            | (data[pos + 9] & 0x7F)
        )
        pos += 10 + tag_size + (10 if (flags & 0x10) else 0)

    # Encontra a primeira trama MPEG confirmada (validada pela trama seguinte).
    start = None
    first = None
    limit = min(size, pos + 256 * 1024)
    i = pos
    while i + 4 <= limit:
        h = _parse_mp3_header(data, i)
        if h is not None:
            nxt = i + h[0]
            if nxt == size or (nxt + 4 <= size and _parse_mp3_header(data, nxt) is not None):
                start = i
                first = h
                break
        i += 1

    if start is None or first is None:
        return None

    _, sr, samples, ver_id, _, chan_mode = first

    # 1. Tenta cabeçalho Xing / Info (VBR ou LAME CBR)
    side_info = (17 if chan_mode == 3 else 32) if ver_id == 3 else (9 if chan_mode == 3 else 17)
    xoff = start + 4 + side_info
    if xoff + 12 <= size and data[xoff:xoff + 4] in (b"Xing", b"Info"):
        flags = struct.unpack(">I", data[xoff + 4:xoff + 8])[0]
        if flags & 0x01:
            frames = struct.unpack(">I", data[xoff + 8:xoff + 12])[0]
            if frames > 0:
                return frames * samples / sr

    # 2. Tenta cabeçalho VBRI (Fraunhofer VBR)
    voff = start + 4 + 32
    if voff + 18 <= size and data[voff:voff + 4] == b"VBRI":
        frames = struct.unpack(">I", data[voff + 14:voff + 18])[0]
        if frames > 0:
            return frames * samples / sr

    # 3. Sem cabeçalho VBR: percorre todas as tramas para obter a duração exata
    total = 0.0
    cur = start
    while cur + 4 <= size:
        h = _parse_mp3_header(data, cur)
        if h is not None and cur + h[0] <= size:
            total += h[2] / h[1]
            cur += h[0]
            continue
        # Pequena tolerância para ressincronização antes de terminar (ex.: fim do áudio / ID3v1)
        found = False
        scan_end = min(size - 4, cur + 2048)
        for j in range(cur + 1, scan_end + 1):
            hj = _parse_mp3_header(data, j)
            if hj is not None and j + hj[0] <= size:
                nxt = j + hj[0]
                if nxt == size or _parse_mp3_header(data, nxt) is not None:
                    cur = j
                    found = True
                    break
        if not found:
            break

    return total if total > 0 else None


def format_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    return f"{total // 60}:{total % 60:02d}"


# ---------- Leitura e escrita de assets/data.js ----------

_JS_TOKEN_RE = re.compile(r'("(?:\\.|[^"\\])*")|(\b[A-Za-z_$][\w$]*\b)\s*:')
_AUDIO_BLOCK_RE = re.compile(r"(window\.AUDIO\s*=\s*\[)(.*?)(\r?\n\];)", re.S)
_ILLUSTRATED_BLOCK_RE = re.compile(r"window\.ILLUSTRATED\s*=\s*\[(.*?)\r?\n\];", re.S)


def _js_obj_to_dict(line: str) -> dict:
    s = line.strip().rstrip(",")

    def repl(m):
        if m.group(1) is not None:
            return m.group(1)
        return f'"{m.group(2)}":'

    s = _JS_TOKEN_RE.sub(repl, s)
    s = re.sub(r",\s*}", "}", s)
    return json.loads(s)


def _format_audio_entry(item: dict) -> str:
    parts = [f'title: {json.dumps(item["title"], ensure_ascii=False)}']
    if item.get("note"):
        parts.append(f'note: {json.dumps(item["note"], ensure_ascii=False)}')
    parts.append(f'duration: {json.dumps(item["duration"], ensure_ascii=False)}')
    parts.append(f'src: {json.dumps(item["src"], ensure_ascii=False)}')
    if item.get("cover"):
        parts.append(f'cover: {json.dumps(item["cover"], ensure_ascii=False)}')
    for k, v in item.items():
        if k not in ("title", "note", "duration", "src", "cover"):
            parts.append(f'{k}: {json.dumps(v, ensure_ascii=False)}')
    return "  { " + ", ".join(parts) + " },"


def read_data_js():
    """Devolve (lista AUDIO, lista de títulos ILLUSTRATED)."""
    text = DATA_FILE.read_text(encoding="utf-8")

    m_audio = _AUDIO_BLOCK_RE.search(text)
    if not m_audio:
        raise ValueError("Não encontrei a lista window.AUDIO em assets/data.js.")

    audios = []
    for raw_line in m_audio.group(2).splitlines():
        s = raw_line.strip()
        if not s or s.startswith("//"):
            continue
        if s.startswith("{"):
            audios.append(_js_obj_to_dict(s))

    illustrated_titles = []
    m_ill = _ILLUSTRATED_BLOCK_RE.search(text)
    if m_ill:
        for t in re.findall(r'title:\s*"((?:\\.|[^"\\])*)"', m_ill.group(1)):
            illustrated_titles.append(json.loads(f'"{t}"'))

    return audios, illustrated_titles


def save_audio_list(audios: list[dict]):
    """Atualiza apenas o bloco window.AUDIO em assets/data.js preservando todo o resto."""
    text = DATA_FILE.read_text(encoding="utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"

    m_audio = _AUDIO_BLOCK_RE.search(text)
    if not m_audio:
        raise ValueError("Não encontrei a lista window.AUDIO em assets/data.js.")

    body = ""
    if audios:
        body = newline + newline.join(_format_audio_entry(a) for a in audios)

    new_text = text[:m_audio.start(2)] + body + text[m_audio.end(2):]
    with open(DATA_FILE, "w", encoding="utf-8", newline="") as f:
        f.write(new_text)


def src_to_relpath(src: str) -> str:
    """Remove ?v=... do caminho src."""
    return src.split("?", 1)[0].strip()


def src_to_file(src: str) -> Path:
    return ROOT / Path(src_to_relpath(src))


def bump_src_version(src: str) -> str:
    """Incrementa ?v=N no src para forçar o browser a carregar a nova versão do MP3."""
    base, *rest = src.split("?", 1)
    if rest:
        m = re.search(r"(?:^|&)v=(\d+)", rest[0])
        if m:
            nxt = int(m.group(1)) + 1
            new_q = re.sub(r"(^|&)v=\d+", rf"\g<1>v={nxt}", rest[0], count=1)
            return f"{base}?{new_q}"
        return f"{base}?{rest[0]}&v=2"
    return f"{base}?v=2"


# ---------- Servidor local embutido (para o botão "Testar página Ouvir") ----------

class _PreviewHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, format, *args):
        pass

    def end_headers(self):
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
        super().end_headers()

    def send_head(self):
        self._range_remaining = None
        path = self.translate_path(self.path)
        range_header = self.headers.get("Range")
        if not range_header or not os.path.isfile(path):
            return super().send_head()

        size = os.path.getsize(path)
        m = re.match(r"bytes=(\d*)-(\d*)", range_header)
        if not m:
            return super().send_head()

        start_s, end_s = m.groups()
        if start_s == "" and end_s == "":
            return super().send_head()
        if start_s == "":
            start = max(0, size - int(end_s))
            end = size - 1
        else:
            start = int(start_s)
            end = int(end_s) if end_s else size - 1

        if start >= size or start > end:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.end_headers()
            return None

        end = min(end, size - 1)
        length = end - start + 1
        f = open(path, "rb")
        f.seek(start)
        self.send_response(206)
        self.send_header("Content-type", self.guess_type(path))
        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(length))
        self.end_headers()
        self._range_remaining = length
        return f

    def copyfile(self, source, outputfile):
        remaining = getattr(self, "_range_remaining", None)
        self._range_remaining = None
        if remaining is None:
            try:
                super().copyfile(source, outputfile)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            return
        try:
            while remaining > 0:
                chunk = source.read(min(65536, remaining))
                if not chunk:
                    break
                outputfile.write(chunk)
                remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            return True
    except OSError:
        return False


# ---------- Diálogos da interface ----------

class AudioFormDialog(tk.Toplevel):
    """Janela de formulário para acrescentar um novo áudio ou editar título/nota."""

    def __init__(self, parent, *, mode: str, illustrated_titles: list[str],
                 existing_titles: set[str], initial: dict, mp3_path: Path | None = None):
        super().__init__(parent)
        self.result = None
        self.mode = mode
        self.illustrated_norm = {normalise(t): t for t in illustrated_titles}
        self.mp3_path = mp3_path

        self.title("Acrescentar áudio-história" if mode == "add" else "Editar título e nota")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()

        frame = ttk.Frame(self, padding=18)
        frame.grid(sticky="nsew")
        frame.columnconfigure(1, weight=1)

        row = 0
        if mode == "add" and mp3_path is not None:
            ttk.Label(frame, text="Ficheiro MP3:", font=("Segoe UI", 9, "bold")).grid(
                row=row, column=0, sticky="w", pady=(0, 8), padx=(0, 10)
            )
            ttk.Label(frame, text=mp3_path.name, foreground="#333").grid(
                row=row, column=1, sticky="w", pady=(0, 8)
            )
            row += 1

        # Lista de sugestões: histórias de "Ler" que ainda não têm áudio + restantes
        sem_audio = [t for t in illustrated_titles if normalise(t) not in existing_titles]
        com_audio = [t for t in illustrated_titles if normalise(t) in existing_titles]
        sugestoes = sorted(sem_audio, key=normalise) + sorted(com_audio, key=normalise)

        ttk.Label(frame, text="Título:", font=("Segoe UI", 9, "bold")).grid(
            row=row, column=0, sticky="w", pady=4, padx=(0, 10)
        )
        self.title_var = tk.StringVar(value=initial.get("title", ""))
        self.title_combo = ttk.Combobox(frame, textvariable=self.title_var, values=sugestoes, width=44)
        self.title_combo.grid(row=row, column=1, sticky="ew", pady=4)
        row += 1

        self.cover_hint = ttk.Label(frame, text="", font=("Segoe UI", 8))
        self.cover_hint.grid(row=row, column=1, sticky="w", pady=(0, 8))
        row += 1

        ttk.Label(frame, text="Nota (opcional):", font=("Segoe UI", 9, "bold")).grid(
            row=row, column=0, sticky="w", pady=4, padx=(0, 10)
        )
        self.note_var = tk.StringVar(value=initial.get("note", ""))
        ttk.Entry(frame, textvariable=self.note_var, width=44).grid(row=row, column=1, sticky="ew", pady=4)
        row += 1

        ttk.Label(
            frame,
            text='Ex.: "só música" (deixar vazio na maioria das histórias)',
            font=("Segoe UI", 8),
            foreground="#666",
        ).grid(row=row, column=1, sticky="w", pady=(0, 8))
        row += 1

        ttk.Label(frame, text="Duração (M:SS):", font=("Segoe UI", 9, "bold")).grid(
            row=row, column=0, sticky="w", pady=4, padx=(0, 10)
        )
        self.duration_var = tk.StringVar(value=initial.get("duration", ""))
        dur_entry = ttk.Entry(frame, textvariable=self.duration_var, width=14)
        dur_entry.grid(row=row, column=1, sticky="w", pady=4)
        row += 1

        if mode == "add":
            ttk.Label(frame, text="Destino:", font=("Segoe UI", 9, "bold")).grid(
                row=row, column=0, sticky="w", pady=(8, 4), padx=(0, 10)
            )
            self.dest_label = ttk.Label(frame, text="", font=("Consolas", 9), foreground="#444")
            self.dest_label.grid(row=row, column=1, sticky="w", pady=(8, 4))
            row += 1

        btns = ttk.Frame(frame)
        btns.grid(row=row, column=0, columnspan=2, sticky="e", pady=(16, 0))
        ttk.Button(btns, text="Cancelar", command=self.destroy).pack(side="right", padx=(8, 0))
        ok_text = "Guardar áudio" if mode == "add" else "Guardar alterações"
        ttk.Button(btns, text=ok_text, command=self._on_ok).pack(side="right")

        self.title_var.trace_add("write", lambda *_: self._update_hints())
        self._update_hints()

        self.bind("<Escape>", lambda e: self.destroy())
        self.bind("<Return>", lambda e: self._on_ok())
        self.title_combo.focus_set()
        self.title_combo.icursor("end")

        # Centrar na janela principal
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{max(20, x)}+{max(20, y)}")

    def _update_hints(self):
        title = self.title_var.get().strip()
        if title and normalise(title) in self.illustrated_norm:
            self.cover_hint.configure(
                text="✓ Corresponde a uma história em Ler — a capa aparecerá no disco de vinil.",
                foreground="#1b7a3d",
            )
        elif title:
            self.cover_hint.configure(
                text="Sem história correspondente em Ler — o disco usará o logótipo da maçã.",
                foreground="#666666",
            )
        else:
            self.cover_hint.configure(
                text="Podes escrever um título novo ou escolher da lista de histórias em Ler.",
                foreground="#666666",
            )

        if self.mode == "add":
            slug = slugify(title) if title else "..."
            self.dest_label.configure(text=f"assets/audio/{slug}.mp3")

    def _on_ok(self):
        title = self.title_var.get().strip()
        note = self.note_var.get().strip()
        duration = self.duration_var.get().strip()

        if not title:
            messagebox.showwarning("Falta o título", "Indica o título da áudio-história.", parent=self)
            return
        if '"' in title or '"' in note:
            messagebox.showwarning("Aspas não permitidas", 'O título e a nota não podem conter aspas (").', parent=self)
            return
        if not re.fullmatch(r"\d+:[0-5]\d", duration):
            messagebox.showwarning(
                "Duração inválida",
                'A duração deve estar no formato minutos:segundos (por exemplo "5:25" ou "14:09").',
                parent=self,
            )
            return

        self.result = {"title": title, "note": note, "duration": duration}
        self.destroy()


# ---------- Janela principal ----------

class AudioManagerApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Gerir Áudios — Conta-me Uma História")
        self.geometry("860x540")
        self.minsize(740, 440)

        self.audios: list[dict] = []
        self.illustrated_titles: list[str] = []
        self.illustrated_norm: set[str] = set()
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
        header.pack(fill="x", pady=(0, 12))
        ttk.Label(header, text="Áudio-histórias da página Ouvir", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="Acrescenta novos MP3, substitui versões antigas ou apaga áudios. "
                 "Quando estiver como queres, faz o commit e push no GitHub Desktop.",
            style="Sub.TLabel",
        ).pack(anchor="w", pady=(2, 0))

        # Barra de ações principais
        actions = ttk.Frame(main)
        actions.pack(fill="x", pady=(0, 10))

        self.btn_add = ttk.Button(actions, text="＋ Acrescentar áudio", command=self.on_add)
        self.btn_add.pack(side="left", padx=(0, 8))

        self.btn_replace = ttk.Button(actions, text="↻ Substituir MP3", command=self.on_replace, state="disabled")
        self.btn_replace.pack(side="left", padx=(0, 8))

        self.btn_edit = ttk.Button(actions, text="✎ Editar título / nota", command=self.on_edit, state="disabled")
        self.btn_edit.pack(side="left", padx=(0, 8))

        self.btn_delete = ttk.Button(actions, text="✕ Apagar áudio", command=self.on_delete, state="disabled")
        self.btn_delete.pack(side="left")

        ttk.Button(actions, text="🌐 Testar página Ouvir", command=self.on_preview).pack(side="right")

        # Tabela de áudios
        table_wrap = ttk.Frame(main)
        table_wrap.pack(fill="both", expand=True)

        cols = ("title", "note", "duration", "file", "cover", "status")
        self.tree = ttk.Treeview(table_wrap, columns=cols, show="headings", selectmode="browse")
        self.tree.heading("title", text="Título")
        self.tree.heading("note", text="Nota")
        self.tree.heading("duration", text="Duração")
        self.tree.heading("file", text="Ficheiro MP3")
        self.tree.heading("cover", text="Capa no disco")
        self.tree.heading("status", text="Estado")

        self.tree.column("title", width=250, anchor="w")
        self.tree.column("note", width=95, anchor="w")
        self.tree.column("duration", width=70, anchor="center")
        self.tree.column("file", width=215, anchor="w")
        self.tree.column("cover", width=110, anchor="center")
        self.tree.column("status", width=80, anchor="center")

        vsb = ttk.Scrollbar(table_wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")

        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        self.tree.bind("<Double-1>", lambda e: self.on_edit() if self._selected_index() is not None else None)

        # Rodapé / barra de estado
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

    def reload_data(self, select_src: str | None = None):
        self.audios, self.illustrated_titles = read_data_js()
        self.illustrated_norm = {normalise(t) for t in self.illustrated_titles}

        self.tree.delete(*self.tree.get_children())
        ordered = sorted(enumerate(self.audios), key=lambda pair: normalise(pair[1]["title"]))

        target_iid = None
        for idx, a in ordered:
            mp3_file = src_to_file(a["src"])
            has_cover = bool(a.get("cover")) or normalise(a["title"]) in self.illustrated_norm
            cover_txt = "Da história" if has_cover else "Maçã"
            status_txt = "OK" if mp3_file.is_file() else "Falta MP3"
            iid = str(idx)
            self.tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    a["title"],
                    a.get("note", ""),
                    a.get("duration", ""),
                    mp3_file.name,
                    cover_txt,
                    status_txt,
                ),
            )
            if select_src and src_to_relpath(a["src"]) == src_to_relpath(select_src):
                target_iid = iid

        if target_iid:
            self.tree.selection_set(target_iid)
            self.tree.see(target_iid)
        self._on_select()
        n = len(self.audios)
        self.count_var.set(f"{n} áudio-história" if n == 1 else f"{n} áudio-histórias")

    def _selected_index(self) -> int | None:
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def _on_select(self, *_):
        has_sel = self._selected_index() is not None
        state = "normal" if has_sel else "disabled"
        self.btn_replace.configure(state=state)
        self.btn_edit.configure(state=state)
        self.btn_delete.configure(state=state)

    def _guess_title(self, mp3_path: Path) -> str:
        stem_slug = slugify(mp3_path.stem)
        for t in self.illustrated_titles:
            if slugify(t) == stem_slug:
                return t
        return re.sub(r"[-_]+", " ", mp3_path.stem).strip()

    # ---------- Ação 1: Acrescentar ----------

    def on_add(self):
        chosen = filedialog.askopenfilename(
            parent=self,
            title="Escolher ficheiro MP3 para acrescentar",
            filetypes=[("Ficheiros de áudio MP3", "*.mp3"), ("Todos os ficheiros", "*.*")],
        )
        if not chosen:
            return

        mp3_path = Path(chosen)
        if mp3_path.suffix.lower() != ".mp3":
            messagebox.showwarning("Formato inválido", "Por favor escolhe um ficheiro .mp3.", parent=self)
            return

        secs = mp3_duration_seconds(mp3_path)
        duration = format_duration(secs) if secs is not None else ""
        if not duration:
            messagebox.showinfo(
                "Duração não detetada",
                "Não consegui ler automaticamente a duração deste MP3. Podes escrevê-la à mão no campo Duração.",
                parent=self,
            )

        existing_titles = {normalise(a["title"]) for a in self.audios}
        dlg = AudioFormDialog(
            self,
            mode="add",
            illustrated_titles=self.illustrated_titles,
            existing_titles=existing_titles,
            initial={"title": self._guess_title(mp3_path), "note": "", "duration": duration},
            mp3_path=mp3_path,
        )
        self.wait_window(dlg)
        if not dlg.result:
            return

        title = dlg.result["title"]
        note = dlg.result["note"]
        duration = dlg.result["duration"]
        slug = slugify(title)
        if not slug:
            messagebox.showerror("Título inválido", "O título tem de conter letras ou números.", parent=self)
            return

        rel_src = f"assets/audio/{slug}.mp3"
        dst_path = AUDIO_DIR / f"{slug}.mp3"

        # Evita duplicados acidentais
        for a in self.audios:
            if normalise(a["title"]) == normalise(title) or src_to_relpath(a["src"]) == rel_src:
                messagebox.showwarning(
                    "Áudio já existe",
                    f'Já existe um áudio para "{a["title"]}" ({src_to_file(a["src"]).name}).\n\n'
                    'Para trocar por uma nova versão, seleciona-o na lista e usa "Substituir MP3".',
                    parent=self,
                )
                return

        if dst_path.exists() and mp3_path.resolve() != dst_path.resolve():
            ok = messagebox.askyesno(
                "Ficheiro já existe na pasta",
                f"Já existe um ficheiro {dst_path.name} em assets/audio/ (mas não está na página Ouvir).\n"
                "Queres substituí-lo pelo novo MP3?",
                parent=self,
            )
            if not ok:
                return

        try:
            AUDIO_DIR.mkdir(parents=True, exist_ok=True)
            if mp3_path.resolve() != dst_path.resolve():
                shutil.copy2(mp3_path, dst_path)

            entry = {"title": title, "duration": duration, "src": rel_src}
            if note:
                entry["note"] = note
            self.audios.append(entry)
            save_audio_list(self.audios)
        except Exception as err:
            messagebox.showerror("Erro ao guardar", f"Não foi possível acrescentar o áudio:\n{err}", parent=self)
            return

        self.reload_data(select_src=rel_src)
        self.set_status(f'✓ "{title}" acrescentada ({duration}).')

    # ---------- Ação 2: Substituir MP3 ----------

    def on_replace(self):
        idx = self._selected_index()
        if idx is None:
            return
        item = self.audios[idx]

        chosen = filedialog.askopenfilename(
            parent=self,
            title=f'Escolher nova versão MP3 para "{item["title"]}"',
            filetypes=[("Ficheiros de áudio MP3", "*.mp3"), ("Todos os ficheiros", "*.*")],
        )
        if not chosen:
            return

        mp3_path = Path(chosen)
        if mp3_path.suffix.lower() != ".mp3":
            messagebox.showwarning("Formato inválido", "Por favor escolhe um ficheiro .mp3.", parent=self)
            return

        secs = mp3_duration_seconds(mp3_path)
        new_duration = format_duration(secs) if secs is not None else item["duration"]
        dst_path = src_to_file(item["src"])

        msg = (
            f'Substituir o MP3 de "{item["title"]}"?\n\n'
            f"Novo ficheiro: {mp3_path.name}\n"
            f"Destino: {src_to_relpath(item['src'])}\n"
            f"Duração: {item['duration']} → {new_duration}\n\n"
            "A versão anterior em assets/audio/ será substituída."
        )
        if not messagebox.askyesno("Confirmar substituição", msg, parent=self):
            return

        try:
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            if mp3_path.resolve() != dst_path.resolve():
                shutil.copy2(mp3_path, dst_path)

            item["duration"] = new_duration
            item["src"] = bump_src_version(item["src"])
            save_audio_list(self.audios)
        except Exception as err:
            messagebox.showerror("Erro ao substituir", f"Não foi possível substituir o MP3:\n{err}", parent=self)
            return

        self.reload_data(select_src=item["src"])
        self.set_status(f'✓ MP3 de "{item["title"]}" substituído (nova duração: {new_duration}).')

    # ---------- Ação 3: Editar título / nota ----------

    def on_edit(self):
        idx = self._selected_index()
        if idx is None:
            return
        item = self.audios[idx]

        existing_titles = {normalise(a["title"]) for i, a in enumerate(self.audios) if i != idx}
        dlg = AudioFormDialog(
            self,
            mode="edit",
            illustrated_titles=self.illustrated_titles,
            existing_titles=existing_titles,
            initial={
                "title": item["title"],
                "note": item.get("note", ""),
                "duration": item.get("duration", ""),
            },
        )
        self.wait_window(dlg)
        if not dlg.result:
            return

        new_title = dlg.result["title"]
        new_note = dlg.result["note"]
        new_duration = dlg.result["duration"]

        if normalise(new_title) in existing_titles:
            messagebox.showwarning(
                "Título duplicado",
                f'Já existe outra áudio-história com o título "{new_title}".',
                parent=self,
            )
            return

        try:
            item["title"] = new_title
            item["duration"] = new_duration
            if new_note:
                item["note"] = new_note
            else:
                item.pop("note", None)
            save_audio_list(self.audios)
        except Exception as err:
            messagebox.showerror("Erro ao guardar", f"Não foi possível guardar as alterações:\n{err}", parent=self)
            return

        self.reload_data(select_src=item["src"])
        self.set_status(f'✓ Alterações em "{new_title}" guardadas.')

    # ---------- Ação 4: Apagar ----------

    def on_delete(self):
        idx = self._selected_index()
        if idx is None:
            return
        item = self.audios[idx]
        rel_path = src_to_relpath(item["src"])
        mp3_path = src_to_file(item["src"])

        msg = (
            f'Tens a certeza que queres apagar "{item["title"]}"?\n\n'
            f"• Será removida da página Ouvir (assets/data.js)\n"
            f"• O ficheiro {rel_path} será apagado\n\n"
            "Se mudares de ideias antes do commit, podes sempre reverter no GitHub Desktop."
        )
        if not messagebox.askyesno("Confirmar eliminação", msg, icon="warning", default="no", parent=self):
            return

        try:
            removed = self.audios.pop(idx)
            save_audio_list(self.audios)

            # Só apaga o ficheiro se mais nenhum registo apontar para ele e estiver dentro de assets/audio/
            still_used = any(src_to_relpath(a["src"]) == rel_path for a in self.audios)
            if not still_used and mp3_path.exists():
                resolved_mp3 = mp3_path.resolve()
                resolved_dir = AUDIO_DIR.resolve()
                if resolved_dir in resolved_mp3.parents:
                    resolved_mp3.unlink()
        except Exception as err:
            messagebox.showerror("Erro ao apagar", f"Não foi possível apagar o áudio:\n{err}", parent=self)
            self.reload_data()
            return

        self.reload_data()
        self.set_status(f'✓ "{removed["title"]}" apagada.')

    # ---------- Testar no browser ----------

    def on_preview(self):
        # Se o servidor.py já estiver a correr na porta 8000, usa-o diretamente.
        if self.preview_server is None and _port_open(8000):
            webbrowser.open("http://localhost:8000/ouvir.html")
            self.set_status("Página Ouvir aberta em http://localhost:8000/ouvir.html.")
            return

        if self.preview_server is None:
            for port in (8000, 8001, 8080, 0):
                try:
                    self.preview_server = ThreadingHTTPServer(("127.0.0.1", port), _PreviewHandler)
                    self.preview_port = self.preview_server.server_address[1]
                    t = threading.Thread(target=self.preview_server.serve_forever, daemon=True)
                    t.start()
                    break
                except OSError:
                    continue

        if self.preview_port:
            url = f"http://localhost:{self.preview_port}/ouvir.html"
            webbrowser.open(url)
            self.set_status(f"Servidor local ativo enquanto esta janela estiver aberta ({url}).")
        else:
            messagebox.showerror("Erro", "Não foi possível iniciar o servidor local de pré-visualização.", parent=self)


def main():
    try:
        app = AudioManagerApp()
        app.mainloop()
    except Exception:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Erro inesperado", traceback.format_exc())
        sys.exit(1)


if __name__ == "__main__":
    main()