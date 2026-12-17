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
DEFAULT_CHUNK_SIZE = 2850
DEFAULT_FRAME_DELAY = 0.50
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


def qr_image(payload: str, size: int) -> Image.Image:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=4,
        border=QR_BORDER,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    if image.width > size or image.height > size:
        image = image.resize((size, size), Image.Resampling.NEAREST)
    canvas = Image.new("RGB", (size, size), "white")
    canvas.paste(image, ((size - image.width) // 2, (size - image.height) // 2))
    return canvas


def show_qr_group(payloads: list[str], window_title: str, lanes: int) -> None:
    """Render 1 large QR, 2 side-by-side QRs, or a 2x2 grid."""
    if len(payloads) == 1:
        cell = 1000
        canvas = qr_image(payloads[0], cell)
    elif lanes == 2:
        cell = 800
        canvas = Image.new("RGB", (cell * 2, cell), "white")
        for lane, payload in enumerate(payloads):
            canvas.paste(qr_image(payload, cell), (lane * cell, 0))
    else:
        cell = 520
        canvas = Image.new("RGB", (cell * 2, cell * 2), "white")
        for lane, payload in enumerate(payloads):
            x = (lane % 2) * cell
            y = (lane // 2) * cell
            canvas.paste(qr_image(payload, cell), (x, y))

    frame = cv2.cvtColor(np.asarray(canvas), cv2.COLOR_RGB2BGR)
    cv2.imshow(window_title, frame)


def run_sender(
    path: Path, chunk_size: int, delay: float, repeat: bool, lanes: int
) -> None:
    manifest, file_id, frames = make_transfer_frames(path, chunk_size)
    groups = [frames[i:i + lanes] for i in range(0, len(frames), lanes)]
    print(f"File: {path.name}")
    print(f"Size: {path.stat().st_size:,} bytes")
    print(f"SHA-256: {sha256_file(path)}")
    print(f"Transfer ID: {file_id}")
    print(f"Data QR frames: {len(frames):,} | Display images per cycle: {len(groups):,}")
    print(f"QR mode: {lanes} lane(s) | Up to {chunk_size:,} Base64 characters per QR")
    print(f"Requested hold time: {delay:.2f}s per image")
    print("Point the Android receiver at the screen and keep the full QR area visible.")
    print("Press Q or ESC to stop. Default repeats the cycle to recover missed frames.")

    window = "Optical File Transfer"
    image_number = 0
    wait_ms = max(1, int(delay * 1000))
    try:
        while True:
            show_qr_group([manifest], window, lanes)
            image_number += 1
            cv2.setWindowTitle(window, f"Optical sender | manifest | image {image_number}")
            key = cv2.waitKey(wait_ms) & 0xFF
            if key in (ord("q"), 27):
                break

            for group_index, group in enumerate(groups, start=1):
                show_qr_group(group, window, lanes)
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
        help="Base64 characters per QR (100–2850; default: 2850)",
    )
    parser.add_argument(
        "--delay", type=float, default=DEFAULT_FRAME_DELAY,
        help="Seconds to hold each displayed image (default: 0.50)",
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
