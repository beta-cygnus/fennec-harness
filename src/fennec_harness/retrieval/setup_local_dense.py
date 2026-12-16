"""Download and verify pinned local ONNX weights for BAAI/bge-small-en-v1.5 (MIT license, zero API spend).

Exact reproducible setup command:
    python -m pip install onnxruntime tokenizers
    python -m fennec_harness.retrieval.setup_local_dense --project-root <repo>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import urllib.request
from pathlib import Path
from typing import Dict

from fennec_harness.control import atomic_write_json, utc_now_iso
from fennec_harness.retrieval.dense_encoder import DEFAULT_PINNED_MODEL_ID, DEFAULT_PINNED_REVISION


PINNED_FILES = {
    "onnx/model.onnx": "model.onnx",
    "tokenizer.json": "tokenizer.json",
    "config.json": "config.json",
}


def download_pinned_bge_small(
    dest_dir: Path,
    *,
    model_id: str = DEFAULT_PINNED_MODEL_ID,
    revision: str = DEFAULT_PINNED_REVISION,
    timeout: float = 120.0,
) -> Dict[str, object]:
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    results: Dict[str, Dict[str, object]] = {}

    for remote_rel, local_name in PINNED_FILES.items():
        url = f"https://huggingface.co/{model_id}/resolve/{revision}/{remote_rel}"
        out_path = dest_dir / local_name
        if not out_path.exists() or out_path.stat().st_size == 0:
            req = urllib.request.Request(
                url, headers={"User-Agent": "fennec-harness-local-dense-setup/0.1"}
            )
            tmp_path = dest_dir / f".{local_name}.part"
            with urllib.request.urlopen(req, timeout=timeout) as resp, tmp_path.open("wb") as fh:
                while True:
                    chunk = resp.read(1024 * 256)
                    if not chunk:
                        break
                    fh.write(chunk)
            tmp_path.replace(out_path)

        h = hashlib.sha256()
        with out_path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 256), b""):
                h.update(chunk)
        results[local_name] = {
            "remote_url": url,
            "bytes": out_path.stat().st_size,
            "sha256": h.hexdigest(),
        }

    manifest = {
        "schema_version": "1.0.0",
        "model_id": model_id,
        "model_revision": revision,
        "license": "MIT",
        "downloaded_utc": utc_now_iso(),
        "files": results,
    }
    atomic_write_json(dest_dir / "model_manifest.json", manifest)
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description="Download pinned local BAAI/bge-small-en-v1.5 ONNX weights")
    ap.add_argument("--project-root", default=".")
    args = ap.parse_args()
    dest = Path(args.project_root).resolve() / "models" / "bge-small-en-v1.5"
    man = download_pinned_bge_small(dest)
    print(json.dumps(man, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
