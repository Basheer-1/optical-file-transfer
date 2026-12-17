# Optical File Transfer

A two-part, offline Python CLI utility that transfers files between nearby devices using animated QR codes and a camera. It does not use a network connection, Wi-Fi, or Bluetooth.

## How it works

1. `sender.py` reads a local file and calculates its SHA-256 digest.
2. The file is compressed with `zlib`, Base64-encoded, and split into chunks.
3. Each data QR frame uses `index|total|file_id|crc32|chunk`.
4. A JSON manifest frame carries the original filename and SHA-256 digest.
5. `receiver.py` scans QR codes, validates CRC32, ignores duplicates, and shows progress.
6. Once all chunks arrive, it reassembles, decompresses, verifies SHA-256, and saves the file.

## Requirements

- Python 3.10+
- A display for the sender and a camera for the receiver

Install (internet is needed only for one-time dependency installation):

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

On Windows activate with `.venv\\Scripts\\activate`.

## Usage

Sender:

```bash
python sender.py ./path/to/file.pdf
```

Receiver:

```bash
python receiver.py
```

Verified files are saved to `./received/` by default.

### Sender options

```bash
python sender.py ./file.pdf --chunk-size 700 --delay 0.12
python sender.py ./file.pdf --once
```

- `--chunk-size`: Base64 characters per data frame. Smaller values make QR codes easier to scan but require more frames.
- `--delay`: Seconds per frame. Increase if the camera misses frames.
- `--once`: Display manifest and data frames once; by default the transfer repeats.

### Receiver options

```bash
python receiver.py --camera 0 --output-dir ./received
```

Use `--camera 1` for another camera device.

## Tuning

Start around `CHUNK_SIZE = 500–700` and `FRAME_DELAY = 0.2–0.4`. Reduce chunk size for dense QR codes; increase delay if frames are missed. Keep the sender display bright and avoid glare.

## Security and limitations

- The receiver needs the manifest before it accepts data frames.
- One active transfer is supported at a time.
- There is no encryption or sender authentication. Anyone who captures all QR frames can reconstruct the file. Do not transfer confidential files unless you add an encryption layer.
- CRC32 detects accidental frame corruption; SHA-256 verifies the reconstructed content. Neither provides confidentiality.
- Large transfers can consume substantial memory because the encoded payload is assembled before decompression.
- Camera/display performance has not been validated across all devices.

No application networking code is used during transfer. Camera access is local and used only to decode displayed QR codes.
