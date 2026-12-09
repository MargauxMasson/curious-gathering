"""Build the public landing page as a static file for GitHub Pages: docs/index.html.

Run after changing agents, stages or the landing template:
    .venv/bin/python scripts/build_public.py
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.main import landing_fragment  # noqa: E402

HEAD = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
    "<title>Curious Gatherings: science talks, small circles and fun networking, run by a team of AI experts</title>"
    '<meta name="description" content="Gatherings for any city: science & beer talks, women\'s circles of 8, '
    'workshops and fun networking, planned by a team of expert AI agents with a human making every decision.">'
    "</head><body>"
)

out = ROOT / "docs" / "index.html"
out.parent.mkdir(exist_ok=True)
out.write_text(HEAD + landing_fragment() + "</body></html>", encoding="utf-8")
(ROOT / "docs" / ".nojekyll").write_text("")
print(f"wrote {out.relative_to(ROOT)} ({out.stat().st_size // 1024} KB)")
