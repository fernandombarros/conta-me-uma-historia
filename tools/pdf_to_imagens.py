#!/usr/bin/env python3
"""Extrai as imagens do PDF "Em imagens" para a galeria do site (imagens.html).

Uso:
    python tools/pdf_to_imagens.py historia_imagens.pdf slug "Título"
    python tools/pdf_to_imagens.py --todas   (converte todas as histórias em assets/data.js)

Gera:
    assets/books/<slug>.imagens.js      -> window.PICTURES = { slug, title, images }
    assets/books/<slug>/imagens/NN.jpg  -> imagens da história (sem margens do PDF)
"""

import io
import json
import re
import sys
import urllib.request
from pathlib import Path

import fitz  # PyMuPDF
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "assets" / "data.js"
WIX_PDF = "https://56dd32b4-427b-445c-9cea-7b1fa07d8724.filesusr.com/ugd/d40862_{id}.pdf"
MAX_WIDTH = 1600
MIN_SIDE = 220   # ignora pequenos ícones/logótipos de cabeçalho ou rodapé


def to_rgb(img):
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA") or "transparency" in img.info:
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, "white")
        bg.paste(img, mask=img.split()[-1])
        return bg
    return img.convert("RGB")


def trim_white(img, threshold=245):
    """Corta margens brancas à volta de uma página renderizada (fallback)."""
    gray = img.convert("L")
    mask = gray.point(lambda p: 255 if p < threshold else 0)
    bbox = mask.getbbox()
    return img.crop(bbox) if bbox else None


def extract_from_doc(doc, slug, title):
    out_dir = ROOT / "assets" / "books" / slug / "imagens"
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.jpg"):
        old.unlink()

    rel_paths = []
    count = 0

    for page in doc:
        page_imgs = []
        blocks = sorted(
            (b for b in page.get_text("dict")["blocks"] if b["type"] == 1),
            key=lambda b: (round(b["bbox"][1]), b["bbox"][0]),
        )
        for b in blocks:
            try:
                img = to_rgb(Image.open(io.BytesIO(b["image"])))
            except Exception:
                continue
            if img.width >= MIN_SIDE and img.height >= MIN_SIDE:
                page_imgs.append(img)

        # Fallback: se a página não tiver imagem embebida, renderiza e corta margens brancas.
        if not page_imgs:
            pix = page.get_pixmap(dpi=150, alpha=False)
            rendered = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            cropped = trim_white(rendered)
            if cropped and cropped.width >= MIN_SIDE and cropped.height >= MIN_SIDE:
                page_imgs.append(cropped)

        for img in page_imgs:
            count += 1
            if img.width > MAX_WIDTH:
                img = img.resize((MAX_WIDTH, round(img.height * MAX_WIDTH / img.width)), Image.LANCZOS)
            name = f"{count:02d}.jpg"
            img.save(out_dir / name, "JPEG", quality=85, optimize=True, progressive=True)
            rel_paths.append(f"assets/books/{slug}/imagens/{name}")

    if not rel_paths:
        raise ValueError("não encontrei nenhuma imagem neste PDF")

    payload = {"slug": slug, "title": title, "images": rel_paths}
    js = "window.PICTURES = " + json.dumps(payload, ensure_ascii=False, indent=1) + ";\n"
    (ROOT / "assets" / "books" / f"{slug}.imagens.js").write_text(js, encoding="utf-8")
    print(f"{slug}: {len(rel_paths)} imagens extraídas")


def main(pdf_source, slug, title):
    if str(pdf_source).startswith(("http://", "https://")):
        req = urllib.request.Request(pdf_source, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read()
        doc = fitz.open(stream=data, filetype="pdf")
    else:
        doc = fitz.open(pdf_source)
    try:
        extract_from_doc(doc, slug, title)
    finally:
        doc.close()


def convert_all():
    """Converte todas as histórias em assets/data.js que tenham o campo `pictures`."""
    source = DATA.read_text(encoding="utf-8")
    start = source.index("window.ILLUSTRATED = [")
    end = source.index("\n];", start)
    block = source[start:end]

    ok, failed = 0, 0
    for match in re.finditer(r"\{[^}]+\}", block):
        obj = match.group(0)
        m_title = re.search(r'title:\s*"([^"]+)"', obj)
        m_slug = re.search(r'book:\s*"([^"]+)"', obj)
        m_wix = re.search(r'pictures:\s*PDF\("([^"]+)"\)', obj)
        m_local = re.search(r'pictures:\s*"([^"]+)"', obj)

        if not (m_title and m_slug and (m_wix or m_local)):
            continue

        title = m_title.group(1)
        slug = m_slug.group(1)
        if m_wix:
            pdf_source = WIX_PDF.format(id=m_wix.group(1))
        else:
            pdf_source = ROOT / m_local.group(1)

        try:
            main(pdf_source, slug, title)
            ok += 1
        except Exception as err:
            print(f"ERRO em {slug}: {err}")
            failed += 1

    print(f"\nConcluído: {ok} histórias convertidas" + (f", {failed} com erro." if failed else "."))
    return 1 if failed else 0


if __name__ == "__main__":
    if len(sys.argv) == 2 and sys.argv[1] == "--todas":
        sys.exit(convert_all())
    if len(sys.argv) < 4:
        print('Uso: python tools/pdf_to_imagens.py <ficheiro.pdf> <slug> "<Título>"')
        print(" ou: python tools/pdf_to_imagens.py --todas")
        sys.exit(1)
    main(sys.argv[1], sys.argv[2], sys.argv[3])