from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
OUT_PDF = ROOT / "assets" / "recebidas"
OUT_MP3 = ROOT / "assets" / "audio"
OUT_PDF.mkdir(parents=True, exist_ok=True)
OUT_MP3.mkdir(parents=True, exist_ok=True)

PDF_BASE = "https://56dd32b4-427b-445c-9cea-7b1fa07d8724.filesusr.com/ugd/d40862_{}.pdf"
MP3_BASE = "https://music.wixstatic.com/mp3/d40862_{}.mp3"

PDFS = [
    ("o-aprendiz-espertalhao", "3142f508f0084c178a9eaa62aacdb8a4"),
    ("hoje-e-o-seu-dia-de-sorte", "c07dbd61e6c7480d92bbd83c78915736"),
    ("yuli-e-o-mar", "03e198462a49415c8c92652c592d61c9"),
    ("itzelina-e-os-raios-de-sol", "77f11d12a558459a92889c3f1aa67ff6"),
    ("branca-e-os-7-surdos", "987d6d18111646a69f611fb1190bbf57"),
    ("trofa-coracao-do-mundo", "aa46dd9b177a44d58c904fe8880cf624"),
    ("zapata-e-espiga", "dbc45f740400414695cebdc5bf4faf9b"),
    ("o-jardim-de-maria", "6e84f03cf1114f01b75161445740dda0"),
    ("um-grande-valor", "3632dab092934c29b52734d11c4cfcdb"),
    ("saudade", "77394c9c64674f78a914d4b4ecc211b6"),
    ("a-prenda-ideal-para-mafalda", "f83725ab70934e2ba2b66821c8eb4e7d"),
    ("a-lua-que-nao-conseguia-crescer", "e02ecd9662ae40a5b8b8c9d66e81e4e9"),
    ("a-gata-e-o-cao", "74a93cc1c6a14e3fbe024226b468690f"),
    ("o-joaquim-e-a-alda", "e0a98033317c40c580edda9d538b0d94"),
    ("o-ratinho-toly", "a039f8b2d8c349a18f0a10fa023d8aa2"),
]

TRACKS = [
    ("pacholinha-e-toc-toc", "d7bb60b534954fec919af6190432307f"),
    ("um-segredo-azul", "7eb6b004ece7423184ca7df457ebf659"),
    ("tomas-e-o-duende", "a0531660bb784eee80171bbe1b880b3e"),
    ("os-guardiaes", "fccdce72b89b42a19cb7431d597b7094"),
    ("brincadeira-de-bruxinha", "491ca604e7c64f51a684280c6a501253"),
    ("uma-prenda-especial", "76ef4e4bc7d94d7dbcc5e25ed2250373"),
    ("tao-diferentes-mas-amigos", "b32ebc28b68a4716bd6fcad49dc5aa6b"),
    ("na-ilha-do-pessegueiro", "bacdd6d6a7904e03bb37dec0fed3fe06"),
    ("as-botas-nao-sao-para-todos", "62e79dc37fd64f9d970dccd7033d03c6"),
    ("rosa-e-azul", "fc8a397267564acb933fb1af236fe714"),
]

print("--- A verificar PDFs recebidos ---")
for slug, pid in PDFS:
    dest = OUT_PDF / f"{slug}.pdf"
    if dest.exists() and dest.read_bytes()[:4] == b"%PDF":
        continue
    url = PDF_BASE.format(pid)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        if not data.startswith(b"%PDF"):
            print(f"ERRO PDF (invalido): {slug}")
            continue
        dest.write_bytes(data)
        print(f"OK PDF: {dest.name} ({len(data) / 1024:.0f} KB)")
    except Exception as e:
        print(f"ERRO PDF {slug}: {e}")

print("\n--- A descarregar 10 audios MP3 ---")
for slug, mid in TRACKS:
    dest = OUT_MP3 / f"{slug}.mp3"
    if dest.exists() and dest.stat().st_size > 10_000:
        print(f"Ja existe MP3: {dest.name}")
        continue
    url = MP3_BASE.format(mid)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=180) as r:
            data = r.read()
        if len(data) < 10_000 or data[:15].lstrip().startswith(b"<"):
            print(f"ERRO MP3 (invalido): {slug}")
            continue
        dest.write_bytes(data)
        print(f"OK MP3: {dest.name} ({len(data) / (1024 * 1024):.2f} MB)")
    except Exception as e:
        print(f"ERRO MP3 {slug}: {e}")

print(f"\nResumo final -> PDFs: {len(list(OUT_PDF.glob('*.pdf')))}/15 | MP3s: {len(list(OUT_MP3.glob('*.mp3')))}/10")
