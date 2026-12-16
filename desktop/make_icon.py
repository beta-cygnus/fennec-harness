"""Generate multi-resolution Windows `.ico` file from Fennec's custom geometric logo."""

from __future__ import annotations

import struct
import sys
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtWidgets import QApplication

# Ensure repo src/ is importable
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from fennec_desktop.theme import fennec_logo_pixmap


def build_ico(output_path: Path, sizes: tuple[int, ...] = (16, 32, 48, 64, 256)) -> None:
    app = QApplication.instance() or QApplication([])
    frames: list[tuple[int, bytes]] = []
    for sz in sizes:
        pm = fennec_logo_pixmap(sz)
        # Render at 1x physical size for ICO PNG frame
        scaled = pm.scaled(sz, sz)
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        scaled.save(buf, "PNG")
        frames.append((sz, bytes(buf.data())))

    # Write standard PNG-in-ICO format (supported by Windows Vista/10/11 & csc.exe /win32icon)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    header = struct.pack("<HHH", 0, 1, len(frames))
    directory = bytearray()
    payload = bytearray()
    offset = 6 + 16 * len(frames)

    for sz, png_bytes in frames:
        w_byte = 0 if sz >= 256 else sz
        h_byte = 0 if sz >= 256 else sz
        directory.extend(struct.pack("<BBBBHHII", w_byte, h_byte, 0, 0, 1, 32, len(png_bytes), offset))
        payload.extend(png_bytes)
        offset += len(png_bytes)

    output_path.write_bytes(header + bytes(directory) + bytes(payload))


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else (REPO_ROOT / "dist" / "Fennec-Desktop" / "fennec.ico")
    build_ico(out)
    print(f"Generated {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
