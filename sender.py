#!/usr/bin/env python3
"""Transmit files as animated QR codes over a screen-to-camera optical link.

Choose 1, 2, or 4 QR codes per displayed image. No network radios are used.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import uuid
import zlib
from pathlib import Path

import cv2
import numpy as np
import qrcode
from PIL import Image

# QR Version 40 / error correction L supports up to 2,953 bytes in byte mode.
# Leave room for the frame header; the Base64 data chunk is capped at 2,850.
DEFAULT_CHUNK_SIZE = 700
DEFAULT_FRAME_DELAY = 0.15
DEFAULT_LANES = 1
QR_BORDER = 4


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def make_transfer_frames(
    path: Path, chunk_size: int = DEFAULT_CHUNK_SIZE
) -> tuple[str, str, list[str]]:
    if not 100 <= chunk_size <= 2850:
        raise ValueError("Chunk size must be between 100 and 2850 characters.")

    original_hash = sha256_file(path)
    compressed = zlib.compress(path.read_bytes(), level=6)
    encoded = base64.b64encode(compressed).decode("ascii")
    chunks = [encoded[i:i + chunk_size] for i in range(0, len(encoded), chunk_size)]
    if not chunks:
        chunks = [""]

    file_id = uuid.uuid4().hex[:12]
    total = len(chunks)
    manifest = json.dumps(
        {
            "type": "OPTQR-META",
            "version": 1,
            "file_id": file_id,
            "filename": path.name,
            "sha256": original_hash,
            "total": total,
        },
        separators=(",", ":"),
    )

    frames = []
    for index, chunk in enumerate(chunks):
        crc = zlib.crc32(chunk.encode("ascii")) & 0xFFFFFFFF
        frames.append(f"{index}|{total}|{file_id}|{crc:08x}|{chunk}")
    return manifest, file_id, frames


def qr_image(payload: str, box_size: int = 8) -> Image.Image:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=box_size,
        border=QR_BORDER,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    return image


def render_qr_group(payloads: list[str], lanes: int) -> np.ndarray:
    """Render QR image pixels once; repeat cycles only display cached frames."""
    if len(payloads) == 1:
        canvas = qr_image(payloads[0], box_size=8)
    elif lanes == 2:
        cell = 800
        canvas = Image.new("RGB", (cell * 2, cell), "white")
        for lane, payload in enumerate(payloads):
            qr = qr_image(payload, box_size=4).resize((cell, cell), Image.Resampling.NEAREST)
            canvas.paste(qr, (lane * cell, 0))
    else:
        cell = 520
        canvas = Image.new("RGB", (cell * 2, cell * 2), "white")
        for lane, payload in enumerate(payloads):
            x = (lane % 2) * cell
            y = (lane // 2) * cell
            qr = qr_image(payload, box_size=3).resize((cell, cell), Image.Resampling.NEAREST)
            canvas.paste(qr, (x, y))
    return cv2.cvtColor(np.asarray(canvas), cv2.COLOR_RGB2BGR)

def run_sender(
    path: Path, chunk_size: int, delay: float, repeat: bool, lanes: int
) -> None:
    manifest, file_id, frames = make_transfer_frames(path, chunk_size)
    groups = [frames[i:i + lanes] for i in range(0, len(frames), lanes)]
    # Pre-render QR pixels once; do not spend each display interval encoding QR images.
    manifest_image = render_qr_group([manifest], lanes)
    group_images = [render_qr_group(group, lanes) for group in groups]
    print(f"File: {path.name}")
    print(f"Size: {path.stat().st_size:,} bytes")
    print(f"SHA-256: {sha256_file(path)}")
    print(f"Transfer ID: {file_id}")
    print(f"Data QR frames: {len(frames):,} | Display images per cycle: {len(groups):,}")
    print(f"QR mode: {lanes} lane(s) | Up to {chunk_size:,} Base64 characters per QR")
    print(f"Requested hold time: {delay:.2f}s per image")
    print("QR frames are pre-rendered for faster repeat cycles.")
    print("Point the Android receiver at the screen and keep the full QR area visible.")
    print("Press Q or ESC to stop. Default repeats the cycle to recover missed frames.")

    window = "Optical File Transfer"
    image_number = 0
    wait_ms = max(1, int(delay * 1000))
    try:
        while True:
            cv2.imshow(window, manifest_image)
            image_number += 1
            cv2.setWindowTitle(window, f"Optical sender | manifest | image {image_number}")
            key = cv2.waitKey(wait_ms) & 0xFF
            if key in (ord("q"), 27):
                break

            for group_index, group_image in enumerate(group_images, start=1):
                cv2.imshow(window, group_image)
                image_number += 1
                cv2.setWindowTitle(
                    window,
                    f"Optical sender | group {group_index}/{len(groups)} | image {image_number}",
                )
                key = cv2.waitKey(wait_ms) & 0xFF
                if key in (ord("q"), 27):
                    return

            if not repeat:
                break
        cv2.waitKey(500)
    finally:
        cv2.destroyAllWindows()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Send a file through a screen-to-camera QR optical link."
    )
    parser.add_argument("file", type=Path, help="File to transmit")
    parser.add_argument(
        "--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE,
        help="Base64 characters per QR (100–2850; default: 700; lower is easier to scan)",
    )
    parser.add_argument(
        "--delay", type=float, default=DEFAULT_FRAME_DELAY,
        help="Seconds to hold each displayed image (default: 0.25)",
    )
    parser.add_argument(
        "--lanes", type=int, choices=(1, 2, 4), default=DEFAULT_LANES,
        help="QR codes per image: 1, 2, or 4 (default: 1)",
    )
    parser.add_argument(
        "--once", action="store_true",
        help="Display the manifest and all data groups only once; default repeats",
    )
    args = parser.parse_args()

    if not args.file.is_file():
        parser.error(f"File does not exist: {args.file}")
    if args.delay <= 0:
        parser.error("--delay must be greater than zero")
    try:
        run_sender(
            args.file, args.chunk_size, args.delay,
            repeat=not args.once, lanes=args.lanes,
        )
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
