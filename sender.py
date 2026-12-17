#!/usr/bin/env python3
"""Transmit a file as animated QR codes (display only; no network radios used)."""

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

# Tune these values for display size, camera focus, and transfer speed.
CHUNK_SIZE = 700
FRAME_DELAY = 0.12  # Seconds per QR frame; increase if the camera misses frames.
QR_BOX_SIZE = 8
QR_BORDER = 3


def sha256_file(path: Path) -> str:
    """Return the SHA-256 digest without loading the entire file into memory."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def make_transfer_frames(
    path: Path, chunk_size: int = CHUNK_SIZE
) -> tuple[str, str, list[str]]:
    """Build a manifest and CRC-protected data frames for one file."""
    if chunk_size < 100:
        raise ValueError("CHUNK_SIZE must be at least 100 characters.")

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
        # Wire format: index|total|file_id|crc32|chunk (zero-based index).
        frames.append(f"{index}|{total}|{file_id}|{crc:08x}|{chunk}")
    return manifest, file_id, frames


def show_qr(payload: str, window_title: str) -> None:
    """Render one QR code in an OpenCV window."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
        box_size=QR_BOX_SIZE,
        border=QR_BORDER,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    image = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    frame = cv2.cvtColor(np.asarray(image), cv2.COLOR_RGB2BGR)
    cv2.imshow(window_title, frame)


def run_sender(path: Path, chunk_size: int, delay: float, repeat: bool) -> None:
    manifest, file_id, frames = make_transfer_frames(path, chunk_size)
    print(f"File: {path.name}")
    print(f"Size: {path.stat().st_size:,} bytes")
    print(f"SHA-256: {sha256_file(path)}")
    print(f"Transfer ID: {file_id} | Data frames: {len(frames)}")
    print("Point the receiver camera at this display. Press Q or ESC to stop.")

    window = "Optical File Transfer - Sender"
    display_counter = 0
    try:
        while True:
            # Repeat the manifest so a receiver joining late can synchronize.
            show_qr(manifest, window)
            display_counter += 1
            cv2.setWindowTitle(window, f"Sender | manifest | frame {display_counter}")
            key = cv2.waitKey(max(1, int(delay * 1000))) & 0xFF
            if key in (ord("q"), 27):
                break

            for index, payload in enumerate(frames, start=1):
                show_qr(payload, window)
                display_counter += 1
                cv2.setWindowTitle(
                    window,
                    f"Sender | data {index}/{len(frames)} | frame {display_counter}",
                )
                key = cv2.waitKey(max(1, int(delay * 1000))) & 0xFF
                if key in (ord("q"), 27):
                    return

            if not repeat:
                break
        cv2.waitKey(500)
    finally:
        cv2.destroyAllWindows()


def main() -> None:
    parser = argparse.ArgumentParser(description="Send a file through animated QR codes.")
    parser.add_argument("file", type=Path, help="File to transmit")
    parser.add_argument("--chunk-size", type=int, default=CHUNK_SIZE)
    parser.add_argument("--delay", type=float, default=FRAME_DELAY, help="Seconds per QR frame")
    parser.add_argument("--once", action="store_true", help="Display the transfer only once")
    args = parser.parse_args()

    if not args.file.is_file():
        parser.error(f"File does not exist: {args.file}")
    if args.delay <= 0:
        parser.error("--delay must be greater than zero")
    run_sender(args.file, args.chunk_size, args.delay, repeat=not args.once)


if __name__ == "__main__":
    main()
