"""Fetch and parse full arXiv HTML (e.g., https://arxiv.org/html/2611.18856v2) into clean structured text."""

from __future__ import annotations

import html
import json
import re
import sys
import urllib.request
from pathlib import Path


def strip_html(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<(h[1-6]|p|div|tr|li|section|br)[^>]*>", "\n", raw)
    raw = re.sub(r"(?i)</(td|th)>", " | ", raw)
    text = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(text)
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def fetch_arxiv_html(arxiv_id: str, out_dir: Path) -> dict:
    url = f"https://arxiv.org/html/{arxiv_id}"
    req = urllib.request.Request(url, headers={"User-Agent": "fennec-harness-research-bot/0.1 (academic-repro)"})
    with urllib.request.urlopen(req, timeout=25.0) as resp:
        raw_html = resp.read().decode("utf-8", errors="replace")
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / f"{arxiv_id}.html"
    txt_path = out_dir / f"{arxiv_id}.txt"
    html_path.write_text(raw_html, encoding="utf-8")
    clean = strip_html(raw_html)
    txt_path.write_text(clean, encoding="utf-8")
    headings = [ln for ln in clean.splitlines() if re.match(r"^(\d+(\.\d+)?|[A-Z](\.\d+)?)\s+[A-Z]", ln) and len(ln) < 120]
    return {
        "arxiv_id": arxiv_id,
        "url": url,
        "html_bytes": len(raw_html),
        "text_chars": len(clean),
        "text_path": str(txt_path),
        "headings_sample": headings[:40],
    }


if __name__ == "__main__":
    aid = sys.argv[1] if len(sys.argv) > 1 else "2611.18856v2"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("research/fulltext")
    print(json.dumps(fetch_arxiv_html(aid, out), indent=2, ensure_ascii=False))
