from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "recebidas"
OUT.mkdir(parents=True, exist_ok=True)

BASE = "https://56dd32b4-427b-445c-9cea-7b1fa07d8724.filesusr.com/ugd/d40862_{}.pdf"

STORIES = [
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

total = 0
for slug, pdf_id in STORIES:
    dest = OUT / f"{slug}.pdf"
    if dest.exists() and dest.read_bytes()[:4] == b"%PDF":
        size = dest.stat().st_size
        total += size
        print(f"Já existe: {dest.name} ({size / 1024:.0f} KB)")
        continue

    url = BASE.format(pdf_id)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = resp.read()
        if not data.startswith(b"%PDF"):
            print(f"ERRO (não parece PDF): {slug}")
            continue
        dest.write_bytes(data)
        total += len(data)
        print(f"OK: {dest.name} ({len(data) / 1024:.0f} KB)")
    except Exception as e:
        print(f"ERRO em {slug}: {e}")

print(f"\nConcluído! Total em assets/recebidas/: {total / (1024 * 1024):.2f} MB")