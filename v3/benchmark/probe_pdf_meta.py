"""Check guess_pdf_metadata on a real arXiv PDF (downloaded to a temp dir)."""

import sys
import tempfile
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fulltext import guess_pdf_metadata, read_pdf_file  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    for arxiv_id in ["1812.05055", "2401.00001"]:
        path = Path(tmp) / f"{arxiv_id}.pdf"
        path.write_bytes(requests.get(f"https://arxiv.org/pdf/{arxiv_id}", timeout=60, headers={"User-Agent": "research-data-da/1.0"}).content)
        text = read_pdf_file(str(path))
        print(arxiv_id, "->", guess_pdf_metadata(text))
        print("   first lines:", [ln.strip()[:60] for ln in text.splitlines()[:6]])
