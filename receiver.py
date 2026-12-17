#!/usr/bin/env python3
"""Receive files from animated QR codes using a local camera."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import time
import zlib
from pathlib import Path

import cv2

DEFAULT_CAMERA_INDEX = 0
OUTPUT_DIR = Path("received")
MAX_TOTAL_FRAMES = 1_000_000


def safe_filename(name: str) -> str:
    """Remove path components and characters unsafe for a local filename."""
    cleaned = Path(name).name
    cleaned = re.sub(r"[^A-Za-z0-9._ -]", "_", cleaned).strip(" .")
    return cleaned or "received_file.bin"


class TransferReceiver:
    """Collect frames for one transfer and verify the reconstructed file."""

    def __init__(self, output_dir: Path):
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.file_id: str | None = None
        self.filename: str | None = None
        self.expected_hash: str | None = None
        self.total: int | None = None
        self.chunks: dict[int, str] = {}
        self.completed = False
        self.last_message = "Point the camera at the sender's QR code."

    def accept(self, payload: str) -> None:
        """Process one decoded QR payload; malformed frames are ignored."""
        if payload.startswith("{"):
            self._accept_manifest(payload)
            return

        parts = payload.split("|", 4)
        if len(parts) != 5:
            return

        try:
            index = int(parts[0])
            total = int(parts[1])
            file_id = parts[2]
            expected_crc = int(parts[3], 16)
            chunk = parts[4]
        except (ValueError, TypeError):
            return

        if total < 1 or total > MAX_TOTAL_FRAMES or index < 0 or index >= total:
            return
        if not re.fullmatch(r"[0-9a-fA-F]{12}", file_id):
            return
        try:
            chunk_bytes = chunk.encode("ascii")
        except UnicodeEncodeError:
            return
        actual_crc = zlib.crc32(chunk_bytes) & 0xFFFFFFFF
        if actual_crc != expected_crc:
            self.last_message = f"Frame {index + 1}: CRC mismatch; ignored."
            return

        # A manifest must arrive first; never mix unrelated transfers.
        if self.file_id != file_id or self.total != total:
            return
        if index in self.chunks:  # Ignore duplicate camera captures.
            return

        self.chunks[index] = chunk
        self.last_message = f"Receiving {len(self.chunks)}/{self.total} frames"
        if len(self.chunks) == self.total:
            self._finish()

    def _accept_manifest(self, payload: str) -> None:
        try:
            meta = json.loads(payload)
            if meta.get("type") != "OPTQR-META" or meta.get("version") != 1:
                return
            file_id = str(meta["file_id"])
            total = int(meta["total"])
            filename = str(meta["filename"])
            digest = str(meta["sha256"])
            if not re.fullmatch(r"[0-9a-fA-F]{12}", file_id):
                return
            if total < 1 or total > MAX_TOTAL_FRAMES:
                return
            if not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
                return
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            return

        if self.file_id != file_id:
            self.chunks.clear()
            self.completed = False
        self.file_id = file_id
        self.total = total
        self.filename = safe_filename(filename)
        self.expected_hash = digest.lower()
        self.last_message = f"Transfer {file_id}: ready ({len(self.chunks)}/{total})"

    def _finish(self) -> None:
        assert self.total is not None
        assert self.filename is not None
        assert self.expected_hash is not None

        try:
            encoded = "".join(self.chunks[i] for i in range(self.total))
            compressed = base64.b64decode(encoded, validate=True)
            data = zlib.decompress(compressed)
        except (KeyError, ValueError, zlib.error) as exc:
            self.last_message = f"Reassembly/decompression failed: {exc}"
            self.chunks.clear()
            return

        actual_hash = hashlib.sha256(data).hexdigest()
        if actual_hash != self.expected_hash:
            self.last_message = "SHA-256 mismatch: file rejected; capture again."
            self.chunks.clear()
            return

        destination = self.output_dir / self.filename
        if destination.exists():
            stem, suffix = destination.stem, destination.suffix
            counter = 1
            while (self.output_dir / f"{stem}_{counter}{suffix}").exists():
                counter += 1
            destination = self.output_dir / f"{stem}_{counter}{suffix}"

        destination.write_bytes(data)
        self.completed = True
        self.last_message = f"Verified and saved: {destination.resolve()}"


def run_receiver(camera_index: int, output_dir: Path) -> None:
    capture = cv2.VideoCapture(camera_index)
    if not capture.isOpened():
        raise RuntimeError(
            f"Could not open camera {camera_index}. Check permissions or try --camera 1."
        )

    decoder = cv2.QRCodeDetector()
    receiver = TransferReceiver(output_dir)
    print("Camera receiver started. Press Q or ESC to quit.")
    try:
        while True:
            ok, frame = capture.read()
            if not ok:
                receiver.last_message = "Camera frame unavailable."
                time.sleep(0.05)
                continue

            try:
                decoded, _points, _straight = decoder.detectAndDecode(frame)
                if decoded:
                    receiver.accept(decoded)
            except cv2.error:
                pass

            progress = (
                f"{len(receiver.chunks)}/{receiver.total}"
                if receiver.total is not None
                else "waiting for manifest"
            )
            cv2.putText(
                frame, f"Received: {progress}", (16, 32),
                cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 180, 0), 2,
            )
            cv2.putText(
                frame, receiver.last_message[:100], (16, 64),
                cv2.FONT_HERSHEY_SIMPLEX, 0.48, (30, 30, 220), 1,
            )
            cv2.imshow("Optical File Transfer - Receiver", frame)

            key = cv2.waitKey(1) & 0xFF
            if key in (ord("q"), 27):
                break

            if receiver.completed:
                print(receiver.last_message)
                # Reset state so the same camera can receive another file.
                receiver.file_id = None
                receiver.filename = None
                receiver.expected_hash = None
                receiver.total = None
                receiver.chunks.clear()
                receiver.completed = False
                receiver.last_message = "Ready for another transfer."
    finally:
        capture.release()
        cv2.destroyAllWindows()


def main() -> None:
    parser = argparse.ArgumentParser(description="Receive a file from animated QR codes.")
    parser.add_argument("--camera", type=int, default=DEFAULT_CAMERA_INDEX)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    args = parser.parse_args()
    run_receiver(args.camera, args.output_dir)


if __name__ == "__main__":
    main()
