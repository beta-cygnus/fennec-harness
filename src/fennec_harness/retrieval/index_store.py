"""Atomic versioned index and champion store with rollback, integrity validation, and interrupted-build recovery."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fennec_harness.control import atomic_write_json, utc_now_iso


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


class IndexIntegrityError(RuntimeError):
    """Raised when a persisted retrieval index is stale, corrupt, or incompatible with active config."""


class VersionedIndexStore:
    """Manages versioned index generations, atomic publication, rollback, and concurrent read safety.

    Directory layout under `<root>/<scope_slug>/<channel>/`:
      - `current.json`          : atomic pointer to active generation_id + previous_generation_id
      - `generations/<gen_id>/` : immutable generation artifacts + `manifest.json`
      - `staging/<tmp_id>/`     : in-progress build directory (auto-cleaned on interrupted-build recovery)
    """

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self._rw_lock = threading.RLock()

    @staticmethod
    def _slug(val: str) -> str:
        return "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in val)

    def channel_dir(self, scope_id: str, channel: str) -> Path:
        return self.base_dir / self._slug(scope_id) / self._slug(channel)

    def recover_interrupted_builds(self) -> List[str]:
        """Remove any stale staging directories left behind by crashed/interrupted builds."""
        cleaned: List[str] = []
        with self._rw_lock:
            if not self.base_dir.exists():
                return cleaned
            for staging_dir in self.base_dir.glob("*/*/staging/*"):
                if staging_dir.is_dir():
                    shutil.rmtree(staging_dir, ignore_errors=True)
                    cleaned.append(str(staging_dir.relative_to(self.base_dir)).replace("\\", "/"))
        return cleaned

    def begin_staging(self, scope_id: str, channel: str, generation_id: str) -> Path:
        cdir = self.channel_dir(scope_id, channel)
        sdir = cdir / "staging" / f"{generation_id}-{os.getpid()}-{int(time.time() * 1000)}"
        sdir.mkdir(parents=True, exist_ok=True)
        return sdir

    def publish_generation(
        self,
        scope_id: str,
        channel: str,
        generation_id: str,
        staging_dir: Path,
        manifest: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Atomically promote a validated staging directory to active generation, retaining previous generation."""
        with self._rw_lock:
            cdir = self.channel_dir(scope_id, channel)
            gens_dir = cdir / "generations"
            gens_dir.mkdir(parents=True, exist_ok=True)
            final_dir = gens_dir / generation_id

            # Compute SHA-256 checksums for all payload files inside staging_dir before publishing
            file_hashes: Dict[str, str] = {}
            for p in sorted(staging_dir.iterdir()):
                if p.is_file() and p.name != "manifest.json":
                    file_hashes[p.name] = sha256_file(p)

            full_manifest = {
                **manifest,
                "schema_version": "1.0.0",
                "scope_id": scope_id,
                "channel": channel,
                "generation_id": generation_id,
                "published_utc": utc_now_iso(),
                "file_sha256": file_hashes,
            }
            atomic_write_json(staging_dir / "manifest.json", full_manifest)

            if final_dir.exists():
                shutil.rmtree(final_dir)
            os.replace(staging_dir, final_dir)

            ptr_path = cdir / "current.json"
            prev_gen: Optional[str] = None
            history: List[str] = []
            if ptr_path.exists():
                try:
                    old_ptr = json.loads(ptr_path.read_text(encoding="utf-8"))
                    old_active = old_ptr.get("active_generation_id")
                    if old_active and old_active != generation_id:
                        prev_gen = old_active
                    history = list(old_ptr.get("history", []))
                except Exception:
                    prev_gen = None
            if prev_gen and prev_gen not in history:
                history.append(prev_gen)

            ptr = {
                "schema_version": "1.0.0",
                "scope_id": scope_id,
                "channel": channel,
                "active_generation_id": generation_id,
                "previous_generation_id": prev_gen,
                "history": history[-5:],
                "updated_utc": utc_now_iso(),
            }
            atomic_write_json(ptr_path, ptr)

            # Prune generations older than active + previous + 2 most recent history
            keep = {generation_id}
            if prev_gen:
                keep.add(prev_gen)
            for h_id in history[-2:]:
                keep.add(h_id)
            for child in gens_dir.iterdir():
                if child.is_dir() and child.name not in keep:
                    shutil.rmtree(child, ignore_errors=True)
            return full_manifest

    def load_active(
        self,
        scope_id: str,
        channel: str,
        expected_requirements: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Path, Dict[str, Any]]:
        """Load and integrity-verify active generation directory + manifest.

        Raises `IndexIntegrityError` if missing, corrupted, checksum mismatch, or incompatible
        with `expected_requirements` (corpus_hash, preprocessing_version, model_revision, metric, etc.).
        """
        with self._rw_lock:
            cdir = self.channel_dir(scope_id, channel)
            ptr_path = cdir / "current.json"
            if not ptr_path.exists():
                raise IndexIntegrityError(f"No published index for {scope_id}/{channel}")
            try:
                ptr = json.loads(ptr_path.read_text(encoding="utf-8"))
            except Exception as exc:
                raise IndexIntegrityError(f"Corrupt index pointer {ptr_path}: {exc}") from exc

            gen_id = ptr.get("active_generation_id")
            if not gen_id:
                raise IndexIntegrityError(f"Missing active_generation_id in {ptr_path}")
            gen_dir = cdir / "generations" / str(gen_id)
            man_path = gen_dir / "manifest.json"
            if not man_path.exists():
                raise IndexIntegrityError(f"Missing manifest for generation {gen_id}")
            try:
                manifest = json.loads(man_path.read_text(encoding="utf-8"))
            except Exception as exc:
                raise IndexIntegrityError(f"Corrupt manifest {man_path}: {exc}") from exc

            # Verify every artifact file checksum
            for fname, expected_sha in manifest.get("file_sha256", {}).items():
                fpath = gen_dir / fname
                if not fpath.exists():
                    raise IndexIntegrityError(f"Missing artifact file {fname} in generation {gen_id}")
                actual_sha = sha256_file(fpath)
                if actual_sha != expected_sha:
                    raise IndexIntegrityError(
                        f"Checksum mismatch for {fname} in {gen_id}: expected {expected_sha[:12]}, got {actual_sha[:12]}"
                    )

            # Verify compatibility requirements (corpus snapshot, preprocessing, model revision, dims, norm, metric)
            if expected_requirements:
                for k, exp_v in expected_requirements.items():
                    act_v = manifest.get(k)
                    if act_v != exp_v:
                        raise IndexIntegrityError(
                            f"Stale/incompatible index {scope_id}/{channel}: manifest[{k!r}]={act_v!r} != expected {exp_v!r}"
                        )
            return gen_dir, manifest

    def rollback_generation(self, scope_id: str, channel: str) -> Optional[Dict[str, Any]]:
        """Atomically revert active generation to previous_generation_id."""
        with self._rw_lock:
            cdir = self.channel_dir(scope_id, channel)
            ptr_path = cdir / "current.json"
            if not ptr_path.exists():
                return None
            ptr = json.loads(ptr_path.read_text(encoding="utf-8"))
            prev_gen = ptr.get("previous_generation_id")
            if not prev_gen:
                return None
            prev_dir = cdir / "generations" / str(prev_gen)
            if not (prev_dir / "manifest.json").exists():
                return None
            old_active = ptr.get("active_generation_id")
            new_ptr = {
                **ptr,
                "active_generation_id": prev_gen,
                "previous_generation_id": old_active,
                "rolled_back_from": old_active,
                "updated_utc": utc_now_iso(),
            }
            atomic_write_json(ptr_path, new_ptr)
            return new_ptr

    def save_champion_state(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """Atomically persist retrieval champion config/profile, keeping previous champion for rollback."""
        with self._rw_lock:
            champ_path = self.base_dir / "champion_state.json"
            prev_state: Optional[Dict[str, Any]] = None
            if champ_path.exists():
                try:
                    old = json.loads(champ_path.read_text(encoding="utf-8"))
                    prev_state = old.get("active")
                except Exception:
                    prev_state = None
            payload = {
                "schema_version": "1.0.0",
                "updated_utc": utc_now_iso(),
                "active": state,
                "previous": prev_state,
            }
            atomic_write_json(champ_path, payload)
            return payload

    def load_champion_state(self) -> Optional[Dict[str, Any]]:
        with self._rw_lock:
            champ_path = self.base_dir / "champion_state.json"
            if not champ_path.exists():
                return None
            try:
                return json.loads(champ_path.read_text(encoding="utf-8"))
            except Exception:
                return None

    def rollback_champion_state(self) -> Optional[Dict[str, Any]]:
        """Atomically swap active champion back to previous champion."""
        with self._rw_lock:
            cur = self.load_champion_state()
            if not cur or not cur.get("previous"):
                return None
            payload = {
                "schema_version": "1.0.0",
                "updated_utc": utc_now_iso(),
                "active": cur["previous"],
                "previous": cur["active"],
                "rolled_back_utc": utc_now_iso(),
            }
            atomic_write_json(self.base_dir / "champion_state.json", payload)
            return payload

    def total_disk_bytes(self) -> int:
        total = 0
        if not self.base_dir.exists():
            return 0
        for p in self.base_dir.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
        return total
