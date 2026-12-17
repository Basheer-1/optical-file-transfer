#!/usr/bin/env python3
"""Transmit files as animated QR codes over a screen-to-camera optical link."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import time
import uuid
import zlib
from pathlib import Path

import cv2
import numpy as np
import qrcode
from PIL import Image

DEFAULT_CHUNK_SIZE = 700
DEFAULT_FRAME_DELAY = 0.15
DEFAULT_LANES = 1
COMPRESSION_LEVEL = 1
QR_BORDER = 4
READ_BLOCK_SIZE = 1024 * 1024


def make_transfer_frames(
    path: Path, chunk_size: int = DEFAULT_CHUNK_SIZE
) -> tuple[str, str, list[str], str]:
    """Hash and compress in one file pass, then build the optical frame payloads."""
    if not 100 <= chunk_size <= 2850:
        raise ValueError("Chunk size must be between 100 and 2850 characters.")

    digest = hashlib.sha256()
    compressor = zlib.compressobj(level=COMPRESSION_LEVEL)
    compressed_parts = []
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(READ_BLOCK_SIZE), b""):
            digest.update(block)
            compressed_parts.append(compressor.compress(block))
    compressed_parts.append(compressor.flush())

    original_hash = digest.hexdigest()
    encoded = base64.b64encode(b"".join(compressed_parts)).decode("ascii")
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
    return manifest, file_id, frames, original_hash


def qr_image(payload: str, box_size: int = 8) -> Image.Image:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=box_size,
        border=QR_BORDER,
    )
    qr.add_data(payload, optimize=0)
    qr.make(fit=True)
    return qr.make_image(fill_color="black", back_color="white").convert("RGB")


def render_qr_group(payloads: list[str], lanes: int) -> np.ndarray:
    """Render one displayed image containing one, two, or four QR codes."""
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
    preparation_start = time.perf_counter()
    manifest, file_id, frames, original_hash = make_transfer_frames(path, chunk_size)
    encoding_done = time.perf_counter()

    groups = [frames[i:i + lanes] for i in range(0, len(frames), lanes)]
    print(f"File: {path.name}")
    print(f"Size: {path.stat().st_size:,} bytes")
    print(f"SHA-256: {original_hash}")
    print(f"Transfer ID: {file_id}")
    print(f"Data QR frames: {len(frames):,} | Display images per cycle: {len(groups):,}")
    print(f"QR mode: {lanes} lane(s) | Up to {chunk_size:,} Base64 characters per QR")
    print(f"Compression: zlib level {COMPRESSION_LEVEL} (fast mode)")
    print(f"File read + hash + compression + framing: {encoding_done - preparation_start:.2f}s")
    print(f"Requested hold time: {delay:.2f}s per image")
    print("Progressive mode: displaying the manifest now; QR images are rendered as needed.")
    print("Press Q or ESC to stop. Default repeats the sequence to recover missed frames.")

    # Render only the manifest before opening the window. Data QR images are generated
    # just before their first display, so a large transfer starts without a full pre-render.
    manifest_image = render_qr_group([manifest], lanes)
    cache: list[np.ndarray | None] = [None] * len(groups)
    window = "Optical File Transfer"
    image_number = 0
    wait_ms = max(1, int(delay * 1000))
    displayed_groups = 0

    try:
        while True:
            cv2.imshow(window, manifest_image)
            image_number += 1
            cv2.setWindowTitle(window, f"Optical sender | manifest | image {image_number}")
            key = cv2.waitKey(wait_ms) & 0xFF
            if key in (ord("q"), 27):
                break

            for group_index, group in enumerate(groups):
                if cache[group_index] is None:
                    render_start = time.perf_counter()
                    cache[group_index] = render_qr_group(group, lanes)
                    render_elapsed = time.perf_counter() - render_start
                    if group_index == 0:
                        print(f"First data QR rendered in {render_elapsed:.2f}s; transfer is running.")
                group_image = cache[group_index]
                cv2.imshow(window, group_image)
                image_number += 1
                displayed_groups += 1
                cv2.setWindowTitle(
                    window,
                    f"Optical sender | group {group_index + 1}/{len(groups)} | image {image_number}",
                )
                key = cv2.waitKey(wait_ms) & 0xFF
                if key in (ord("q"), 27):
                    return

            if not repeat:
                break
        cv2.waitKey(500)
    finally:
        cv2.destroyAllWindows()
        rendered_count = sum(item is not None for item in cache)
        print(f"QR groups rendered and cached: {rendered_count:,}/{len(groups):,}")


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
        help="Seconds to hold each displayed image (default: 0.15)",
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
