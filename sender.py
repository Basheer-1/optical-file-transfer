#!/usr/bin/env python3
"""Transmit files as animated QR codes over a screen-to-camera optical link."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import tempfile
import time
import uuid
import zlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import cv2
import numpy as np
import qrcode
from PIL import Image

DEFAULT_CHUNK_SIZE = 700
DEFAULT_FRAME_DELAY = 0.15
DEFAULT_LANES = 1
DEFAULT_WORKERS = min(4, os.cpu_count() or 1)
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


def qr_version_for(payload: str) -> int:
    """Calculate the required QR version once instead of fitting every frame."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        border=QR_BORDER,
    )
    qr.add_data(payload, optimize=0)
    qr.make(fit=True)
    return qr.version


def _qr_image(payload: str, version: int, box_size: int) -> Image.Image:
    qr = qrcode.QRCode(
        version=version,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=box_size,
        border=QR_BORDER,
    )
    qr.add_data(payload, optimize=0)
    qr.make(fit=False)
    return qr.make_image(fill_color="black", back_color="white").convert("RGB")


def _render_group_file(task: tuple[tuple[str, ...], int, int, str]) -> float:
    """Worker: render one display image and write it to the temporary PNG cache."""
    payloads, lanes, version, output_path = task
    started = time.perf_counter()

    if len(payloads) == 1:
        canvas = _qr_image(payloads[0], version, box_size=8)
    elif lanes == 2:
        cell = 800
        canvas = Image.new("RGB", (cell * 2, cell), "white")
        for lane, payload in enumerate(payloads):
            qr = _qr_image(payload, version, box_size=4).resize(
                (cell, cell), Image.Resampling.NEAREST
            )
            canvas.paste(qr, (lane * cell, 0))
    else:
        cell = 520
        canvas = Image.new("RGB", (cell * 2, cell * 2), "white")
        for lane, payload in enumerate(payloads):
            x = (lane % 2) * cell
            y = (lane // 2) * cell
            qr = _qr_image(payload, version, box_size=3).resize(
                (cell, cell), Image.Resampling.NEAREST
            )
            canvas.paste(qr, (x, y))

    canvas.save(output_path, format="PNG", optimize=False)
    return time.perf_counter() - started


def run_sender(
    path: Path, chunk_size: int, delay: float, repeat: bool,
    lanes: int, workers: int,
) -> None:
    preparation_start = time.perf_counter()
    manifest, file_id, frames, original_hash = make_transfer_frames(path, chunk_size)
    encoding_done = time.perf_counter()

    groups = [frames[i:i + lanes] for i in range(0, len(frames), lanes)]
    # All normal data frames have the same payload length. Use the longest frame
    # to determine one QR version, then reuse it for every data QR.
    data_version = qr_version_for(max(frames, key=len))
    manifest_version = qr_version_for(manifest)

    print(f"File: {path.name}")
    print(f"Size: {path.stat().st_size:,} bytes")
    print(f"SHA-256: {original_hash}")
    print(f"Transfer ID: {file_id}")
    print(f"Data QR frames: {len(frames):,} | Display images per cycle: {len(groups):,}")
    print(f"QR mode: {lanes} lane(s) | Up to {chunk_size:,} Base64 characters per QR")
    print(f"Compression: zlib level {COMPRESSION_LEVEL} (fast mode)")
    print(f"File read + hash + compression + framing: {encoding_done - preparation_start:.2f}s")
    print(f"QR rendering workers: {workers}")
    print("Rendering all QR images before starting playback...")

    render_start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="optqr-cache-") as cache_dir:
        cache_path = Path(cache_dir)
        manifest_path = cache_path / "manifest.png"
        _render_group_file(((manifest,), 1, manifest_version, str(manifest_path)))

        tasks = (
            (tuple(group), lanes, data_version, str(cache_path / f"frame-{i:08d}.png"))
            for i, group in enumerate(groups)
        )
        completed = 0
        with ProcessPoolExecutor(max_workers=workers) as pool:
            for _elapsed in pool.map(_render_group_file, tasks, chunksize=8):
                completed += 1
                if completed % 250 == 0 or completed == len(groups):
                    print(f"Rendered {completed:,}/{len(groups):,} display images...", flush=True)

        render_elapsed = time.perf_counter() - render_start
        print(f"QR rendering complete: {len(groups):,} data images in {render_elapsed:.2f}s")
        print("Starting playback. All frames are cached; repeats do not render again.")
        print("Press Q or ESC to stop. Default repeats the sequence to recover missed frames.")

        window = "Optical File Transfer"
        image_number = 0
        wait_ms = max(1, int(delay * 1000))
        try:
            while True:
                manifest_image = cv2.imread(str(manifest_path))
                cv2.imshow(window, manifest_image)
                image_number += 1
                cv2.setWindowTitle(window, f"Optical sender | manifest | image {image_number}")
                key = cv2.waitKey(wait_ms) & 0xFF
                if key in (ord("q"), 27):
                    break

                for group_index in range(len(groups)):
                    image_path = cache_path / f"frame-{group_index:08d}.png"
                    frame_image = cv2.imread(str(image_path))
                    cv2.imshow(window, frame_image)
                    image_number += 1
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
        "--workers", type=int, default=DEFAULT_WORKERS,
        help=f"Parallel QR rendering processes (default: {DEFAULT_WORKERS})",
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
    if args.workers < 1:
        parser.error("--workers must be at least 1")
    try:
        run_sender(
            args.file, args.chunk_size, args.delay,
            repeat=not args.once, lanes=args.lanes, workers=args.workers,
        )
    except ValueError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
