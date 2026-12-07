#!/usr/bin/env python3
"""Publica as histórias novas que estão em novas-historias/.

Uma história nova é um ficheiro .txt com os detalhes, mais os ficheiros que ele indica.
Tudo fica na pasta novas-historias/. O .txt tem uma linha por campo:

              Título: O Título da História
              Idade: 5 a 9
              Frase: Uma frase curta que aparece na página da história.
              Estado: rascunho          (opcional: "rascunho" ou "publicar", por omissão "publicar")
              Destaque: sim             (opcional: "sim" ou "não"; a história em destaque aparece na página inicial)
              Texto: Nome do ficheiro do texto.pdf
              Capa: Nome da imagem.png  (opcional: .png, .jpg, .jpeg ou .webp)
              Quiz: Nome do quiz.pdf    (opcional)
              Respostas: A, B, D, C...  (obrigatória se houver Quiz: a letra certa de cada pergunta)
              Imagens: Nome da história em imagens.pdf   (opcional)

Se não houver a linha "Texto:", o PDF do texto tem de ter o mesmo nome que o .txt.
A imagem da capa é a que se indica em "Capa:". É a que aparece nos cartões, na página do livro
e no destaque da página inicial. Sem "Capa:", usa-se a primeira ilustração da história.

Um .txt sem texto (sem PDF) muda uma história que já existe (Estado e/ou Destaque).

Para cada história nova, o script:
  1. cria o livro para o leitor do site (tools/pdf_to_book.py);
  2. guarda a capa (assets/books/<slug>/capa.jpg);
  3. se houver quiz, cria as perguntas com as respostas certas (tools/pdf_to_quiz.py);
  4. se houver história em imagens, guarda o PDF (assets/books/<slug>/imagens.pdf) e extrai as imagens (tools/pdf_to_imagens.py);
  5. acrescenta a história à lista de assets/data.js;
  6. cria o EPUB e o PDF para descarregar (tools/export_books.py);
  7. move os ficheiros para novas-historias/feitas/.

Modos especiais:
  python3 tools/add_story.py --teste   (pré-visualiza em /previa/ sem mexer em assets/data.js nem mover ficheiros)
  python3 tools/add_story.py --limpar  (remove os ficheiros temporários criados pelo --teste)
"""

import json
import re
import shutil
import sys
import unicodedata
from pathlib import Path

from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
import export_books    # noqa: E402
import pdf_to_book     # noqa: E402
import pdf_to_imagens  # noqa: E402
import pdf_to_quiz     # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
INBOX = ROOT / "novas-historias"
DONE = INBOX / "feitas"
DATA = ROOT / "assets" / "data.js"
TEST_FILE = ROOT / "previa" / "rascunho.js"
TEMPLATE = "modelo.txt"  # o modelo que o autor copia; não é uma história
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
PDF_EXT = {".pdf"}
CAPA_WIDTH = 1400


def normalise(text):
    """Minúsculas, sem acentos: 'Título' -> 'titulo'."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower().strip()


def slugify(title):
    """'Laçarote, o Cavaleiro' -> 'lacarote-o-cavaleiro'."""
    return re.sub(r"[^a-z0-9]+", "-", normalise(title)).strip("-")


def read_text(path):
    """Lê um .txt em UTF-8 ou, se vier do Bloco de Notas antigo do Windows, em ANSI."""
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


def read_details(path):
    details = {}
    for line in read_text(path).splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            details[normalise(key)] = value.strip()
    return details


def parse_age(value):
    """'5 a 9' -> (5, 9); '7' -> (7, 7)."""
    numbers = [int(n) for n in re.findall(r"\d+", value)]
    if not numbers:
        raise ValueError('falta a linha "Idade:" (por exemplo "Idade: 5 a 9")')
    return numbers[0], numbers[-1]


def parse_flags(details):
    """Estado e Destaque. Devolve (draft, featured); None quando a linha não existe."""
    estado = normalise(details.get("estado", ""))
    if estado and estado not in ("rascunho", "publicar"):
        raise ValueError('"Estado:" tem de ser "rascunho" ou "publicar"')
    destaque = normalise(details.get("destaque", ""))
    if destaque and destaque not in ("sim", "nao"):
        raise ValueError('"Destaque:" tem de ser "sim" ou "não"')
    draft = None if not estado else estado == "rascunho"
    featured = None if not destaque else destaque == "sim"
    return draft, featured


def parse_answers(value):
    """'A, B, D' (ou 'ABD', ou '1-A, 2-B') -> [0, 1, 3]."""
    if not value.strip():
        raise ValueError('falta a linha "Respostas:" com a letra certa de cada pergunta '
                         '(por exemplo "Respostas: A, B, D, C")')
    cleaned = re.sub(r"\d+\s*[-.):]\s*", "", value)
    letters = []
    for token in re.findall(r"[^\s,;.\-–]+", cleaned):
        if not re.fullmatch(r"[A-Ha-h]+", token):
            raise ValueError(f'em "Respostas:", "{token}" não é uma resposta (usa letras de A a H)')
        letters.extend(token.upper())
    return [pdf_to_quiz.LETTERS.index(letter) for letter in letters]


# ---------- Ficheiros da pasta novas-historias ----------

def inbox_files():
    return [p for p in INBOX.iterdir() if p.is_file()]


def find_file(name, files, kinds=None):
    """Procura na pasta o ficheiro indicado, sem ligar a maiúsculas nem a acentos.
    Aceita também o nome sem a extensão (o Windows costuma escondê-la)
    e, nas imagens, qualquer extensão aceite (.png, .jpg, .jpeg, .webp)."""
    wanted = normalise(name)
    found = [p for p in files if normalise(p.name) == wanted]
    if not found:
        candidates = [p for p in files if not kinds or p.suffix.lower() in kinds]
        found = [p for p in candidates if normalise(p.stem) == wanted]
        if not found and kinds and Path(name).suffix.lower() in kinds:
            stem = normalise(Path(name).stem)
            found = [p for p in candidates if normalise(p.stem) == stem]
    if len(found) > 1:
        raise ValueError(f'há mais do que um ficheiro com o nome "{name}"')
    return found[0] if found else None


def resolve(txt, details):
    """Descobre os ficheiros desta história. Devolve ({campo: caminho}, [problemas])."""
    files = [p for p in inbox_files() if p != txt]
    wanted = [  # (campo, linha do .txt, extensões aceites)
        ("texto", "Texto", PDF_EXT),
        ("capa", "Capa", IMAGE_EXT),
        ("quiz", "Quiz", PDF_EXT),
        ("imagens", "Imagens", PDF_EXT),
    ]
    found, problems = {}, []
    for key, label, kinds in wanted:
        # Se alguém colar o caminho completo (C:\...\ficheiro.pdf), fica só o nome do ficheiro.
        name = details.get(key, "").strip().strip('"“”').replace("\\", "/").split("/")[-1].strip()
        try:
            if not name:
                if key == "texto":  # sem a linha "Texto:", o PDF do texto tem o mesmo nome que o .txt
                    path = find_file(txt.stem + ".pdf", files, kinds)
                    if path:
                        found[key] = path
                continue
            path = find_file(name, files, kinds)
        except ValueError as error:
            problems.append(str(error))
            continue
        if path is None:
            problems.append(f'não encontrei na pasta novas-historias o ficheiro "{name}" (da linha "{label}:")')
        elif path.suffix.lower() not in kinds:
            tipos = ", ".join(sorted(k.lstrip(".") for k in kinds))
            problems.append(f'o ficheiro "{path.name}" (da linha "{label}:") tem de ser {tipos}')
        else:
            found[key] = path
    return found, problems


# ---------- Lista do site (assets/data.js) ----------

def story_entry(title, slug, blurb, age, draft, featured, quiz=False, pictures=False):
    """Linha nova para a lista ILLUSTRATED de assets/data.js."""
    flags = ("draft: true, " if draft else "") + ("featured: true, " if featured else "")
    extras = ""
    if quiz:  # "quiz" também é preciso: o livro só mostra o botão "Consegues acertar?" se existir
        extras += f', quiz: "quiz.html?h={slug}", quizPage: true'
    if pictures:
        extras += f', pictures: "assets/books/{slug}/imagens.pdf"'
    return (f'  {{ title: {json.dumps(title, ensure_ascii=False)}, book: "{slug}", {flags}'
            f'blurb: {json.dumps(blurb, ensure_ascii=False)}, age: [{age[0]}, {age[1]}], '
            f'cover: "assets/books/{slug}/capa.jpg"{extras} }},')


def add_entry(entry, slug):
    source = DATA.read_text(encoding="utf-8")
    lines = source.split("\n")
    # Uma entrada antiga com o mesmo livro (por exemplo de uma história apagada à mão) sai da lista.
    kept = [line for line in lines
            if not (f'book: "{slug}", ' in line and line.strip().startswith("{ title:") and line.rstrip().endswith("},"))]
    if len(kept) != len(lines):
        print(f"Tirei da lista do site uma entrada antiga de '{slug}'.")
    source = "\n".join(kept)
    start = source.index("window.ILLUSTRATED = [")
    end = source.index("\n];", start)  # fim da lista
    DATA.write_text(source[:end] + "\n" + entry + source[end:], encoding="utf-8")


def unfeature_all():
    """Só uma história pode estar em destaque."""
    source = DATA.read_text(encoding="utf-8")
    DATA.write_text(source.replace("featured: true, ", ""), encoding="utf-8")


def set_flags(slug, draft=None, featured=None):
    """Muda o rascunho e o destaque de uma história que já está no site."""
    lines = DATA.read_text(encoding="utf-8").split("\n")
    found = [i for i, line in enumerate(lines) if f'book: "{slug}", ' in line]
    if len(found) != 1:
        raise ValueError(f"não encontrei a história '{slug}' na lista do site")
    i = found[0]
    keep_draft = ("draft: true, " in lines[i]) if draft is None else draft
    keep_featured = ("featured: true, " in lines[i]) if featured is None else featured
    if featured:
        lines = [line.replace("featured: true, ", "") for line in lines]  # tira o destaque da anterior
    line = lines[i].replace("draft: true, ", "").replace("featured: true, ", "")
    tokens = ("draft: true, " if keep_draft else "") + ("featured: true, " if keep_featured else "")
    lines[i] = line.replace(f'book: "{slug}", ', f'book: "{slug}", ' + tokens, 1)
    DATA.write_text("\n".join(lines), encoding="utf-8")


# ---------- Capa ----------

def make_capa(slug, image):
    """Grava assets/books/<slug>/capa.jpg: a imagem fornecida ou, sem ela, a primeira ilustração grande."""
    book_dir = export_books.BOOKS / slug
    if image:
        source = image
    else:
        book = export_books.load_js(export_books.BOOKS / f"{slug}.js")
        big = next((b for b in book["blocks"] if b["type"] == "img" and not b.get("small")), None)
        if not big:
            raise ValueError('a história não tem ilustrações e não foi indicada uma imagem na linha "Capa:"')
        source = book_dir / big["src"].split("/")[-1]
        print('Atenção: não foi indicada uma imagem na linha "Capa:". Usei a primeira ilustração da história.')

    img = ImageOps.exif_transpose(Image.open(source))
    if img.mode in ("RGBA", "LA") or "transparency" in img.info:  # PNG com fundo transparente
        img = img.convert("RGBA")
        background = Image.new("RGB", img.size, "white")
        background.paste(img, mask=img.split()[-1])
        img = background
    else:
        img = img.convert("RGB")
    if img.width > CAPA_WIDTH:
        img = img.resize((CAPA_WIDTH, round(img.height * CAPA_WIDTH / img.width)), Image.LANCZOS)
    book_dir.mkdir(parents=True, exist_ok=True)
    img.save(book_dir / "capa.jpg", "JPEG", quality=85, optimize=True, progressive=True)


# ---------- Rascunho temporário (--teste / --limpar) ----------

def read_test_slugs():
    if not TEST_FILE.exists():
        return []
    lines = TEST_FILE.read_text(encoding="utf-8").splitlines()
    if lines and lines[0].startswith("// TEST_SLUGS:"):
        return json.loads(lines[0].split(":", 1)[1].strip())
    return []


def cleanup_test():
    """Remove os ficheiros temporários gerados pelo modo --teste, sem tocar em histórias já publicadas."""
    slugs = read_test_slugs()
    data_text = DATA.read_text(encoding="utf-8") if DATA.exists() else ""
    removed = []
    for slug in slugs:
        if f'book: "{slug}"' in data_text:
            continue
        (export_books.BOOKS / f"{slug}.js").unlink(missing_ok=True)
        (export_books.BOOKS / f"{slug}.quiz.js").unlink(missing_ok=True)
        (export_books.BOOKS / f"{slug}.imagens.js").unlink(missing_ok=True)
        shutil.rmtree(export_books.BOOKS / slug, ignore_errors=True)
        for ext in ("epub", "pdf"):
            (export_books.OUT / f"{slug}.{ext}").unlink(missing_ok=True)
        removed.append(slug)
    TEST_FILE.unlink(missing_ok=True)
    return removed


def write_test_file(entries):
    slugs = [slug for slug, _ in entries]
    lines = [
        f"// TEST_SLUGS: {json.dumps(slugs)}",
        "// Ficheiro temporário de teste gerado por tools/add_story.py --teste.",
        "(function () {",
        "  const extras = [",
        *[f"  {entry}" for _, entry in entries],
        "  ];",
        "  if (extras.some((e) => e.featured)) {",
        '    window.ILLUSTRATED.forEach((s) => { delete s.featured; });',
        "  }",
        "  const slugs = new Set(extras.map((e) => e.book));",
        "  window.ILLUSTRATED = window.ILLUSTRATED.filter((s) => !slugs.has(s.book)).concat(extras);",
        "  window.PUBLISHED = window.ILLUSTRATED.filter((s) => window.PREVIEW || !s.draft);",
        "})();",
        "",
    ]
    TEST_FILE.parent.mkdir(parents=True, exist_ok=True)
    TEST_FILE.write_text("\n".join(lines), encoding="utf-8")


# ---------- Publicar ----------

def undo(slug, data_before):
    """Repõe o site como estava antes de tentar publicar esta história."""
    DATA.write_text(data_before, encoding="utf-8")
    (export_books.BOOKS / f"{slug}.js").unlink(missing_ok=True)
    (export_books.BOOKS / f"{slug}.quiz.js").unlink(missing_ok=True)
    (export_books.BOOKS / f"{slug}.imagens.js").unlink(missing_ok=True)
    shutil.rmtree(export_books.BOOKS / slug, ignore_errors=True)
    for ext in ("epub", "pdf"):
        (export_books.OUT / f"{slug}.{ext}").unlink(missing_ok=True)


def move_done(*files):
    DONE.mkdir(exist_ok=True)
    for f in files:
        shutil.move(str(f), DONE / f.name)


def publish(txt, details, found, test=False):
    title = details.get("titulo", "")
    if not title:
        raise ValueError('falta a linha "Título:" no ficheiro .txt')
    if '"' in title:
        raise ValueError("o título não pode ter aspas (\")")
    blurb = details.get("frase", "")
    if not blurb:
        raise ValueError('falta a linha "Frase:" no ficheiro .txt')
    age = parse_age(details.get("idade", ""))
    draft, featured = parse_flags(details)
    draft = True if test else bool(draft)
    featured = bool(featured)

    slug = slugify(title)
    if (export_books.BOOKS / f"{slug}.js").exists():
        raise ValueError(f"já existe uma história com o nome '{slug}'")

    # O questionário lê-se já, antes de tudo o resto: se o PDF ou as respostas não baterem certo, pára aqui.
    quiz = None
    if found.get("quiz"):
        quiz = pdf_to_quiz.build(found["quiz"], slug, parse_answers(details.get("respostas", "")))
    elif details.get("respostas"):
        print('Atenção: há uma linha "Respostas:" mas não há "Quiz:". Ignorei as respostas.')

    print(f"A {'testar' if test else 'publicar'} '{title}' ({slug})...")
    data_before = DATA.read_text(encoding="utf-8")
    try:
        pdf_to_book.main(str(found["texto"]), slug, title)
        make_capa(slug, found.get("capa"))
        if quiz:
            pdf_to_quiz.save(quiz)
        if found.get("imagens"):
            shutil.copy(found["imagens"], export_books.BOOKS / slug / "imagens.pdf")
            pdf_to_imagens.main(str(found["imagens"]), slug, title)
        entry = story_entry(title, slug, blurb, age, draft, featured,
                            quiz=bool(quiz), pictures=bool(found.get("imagens")))
        if not test:
            if featured:
                unfeature_all()
            add_entry(entry, slug)
        export_books.main([slug])
    except Exception:
        undo(slug, data_before)
        raise

    extras = [x for x, ok in (("quiz", quiz), ("história em imagens", found.get("imagens"))) if ok]
    if test:
        print(f"'{title}' pronta para pré-visualização em /previa/"
              f"{' (com ' + ' e '.join(extras) + ')' if extras else ''}.")
        return slug, entry

    move_done(txt, *found.values())
    print(f"'{title}' publicada{' como rascunho' if draft else ''}"
          f"{' (com ' + ' e '.join(extras) + ')' if extras else ''}.")
    return None


def update(txt, details, found):
    """Muda o Estado ou o Destaque de uma história que já está no site."""
    title = details.get("titulo", "")
    if not title:
        raise ValueError('falta a linha "Título:" no ficheiro .txt')
    if found:
        raise ValueError("a capa, o quiz e a história em imagens só se juntam quando se publica a história "
                         'com o PDF do texto (linha "Texto:")')
    draft, featured = parse_flags(details)
    if draft is None and featured is None:
        raise ValueError('nada para mudar: indique "Estado:" ou "Destaque:"')
    slug = slugify(title)
    if not (export_books.BOOKS / f"{slug}.js").exists():
        raise ValueError(f"não encontrei a história '{title}'. Para uma história nova, carregue também o PDF do texto.")

    data_before = DATA.read_text(encoding="utf-8")
    try:
        set_flags(slug, draft, featured)
    except Exception:
        DATA.write_text(data_before, encoding="utf-8")
        raise
    move_done(txt)
    print(f"'{title}' atualizada.")


def main():
    args = set(sys.argv[1:])
    if "--limpar" in args:
        removed = cleanup_test()
        if removed:
            print(f"Limpei o teste anterior: {', '.join(removed)}.")
        else:
            print("Não havia nenhum teste temporário para limpar.")
        return 0

    test = "--teste" in args
    cleanup_test()

    failed = False
    claimed = set()   # ficheiros que pertencem a alguma história
    test_entries = []
    stories = [t for t in sorted(INBOX.glob("*.txt")) if normalise(t.name) != TEMPLATE]

    for txt in stories:
        try:
            details = read_details(txt)
            found, problems = resolve(txt, details)
            claimed.update(found.values())
            if problems:
                for problem in problems:
                    print(f"{txt.name}: {problem}.")
                failed = True
                continue
            if "texto" in found:
                res = publish(txt, details, found, test=test)
                if res:
                    test_entries.append(res)
            elif test:
                print(f"{txt.name}: modo de teste ignorou alteração de história já publicada.")
            else:
                update(txt, details, found)
        except Exception as error:
            print(f"{txt.name}: não consegui {'testar' if test else 'publicar'} ({error}).")
            failed = True

    if test and test_entries:
        write_test_file(test_entries)

    # PDFs e imagens que nenhum .txt indica.
    for path in sorted(inbox_files()):
        if path.suffix.lower() in PDF_EXT | IMAGE_EXT and path not in claimed:
            print(f"{path.name}: não sei a que história pertence. Falta o ficheiro .txt da história, "
                  f"ou o nome deste ficheiro não está nele.")
            failed = True

    if not failed and not stories:
        print("Não há histórias novas em novas-historias/.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())