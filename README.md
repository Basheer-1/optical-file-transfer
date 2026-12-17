# Optical File Transfer

A two-part, offline Python CLI utility that transfers files between nearby devices using animated QR codes and a camera. The file transfer itself uses only light from the sender's display and the receiver's camera: no Wi-Fi, Bluetooth, or internet connection is used.

## How it works

1. `sender.py` reads a local file and calculates its SHA-256 digest.
2. The sender reads the file once while calculating SHA-256 and compressing with fast zlib level 1, then Base64-encodes it and splits it into QR-sized chunks.
3. Each data QR frame uses `index|total|file_id|crc32|chunk`.
4. A JSON manifest frame carries the original filename and SHA-256 digest.
5. The Android receiver scans QR codes, validates CRC32, ignores duplicates, and shows progress.
6. Once all chunks arrive, it reassembles, decompresses, verifies SHA-256, and lets you save the file.

## Requirements

- Python 3.10+
- A display for the sender and a camera for the receiver

Install dependencies:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

On Fish, activate with `source .venv/bin/activate.fish`. On Windows use `.venv\\Scripts\\activate`.

## Usage

Sender (recommended starting point):

```bash
python sender.py ./path/to/file.pdf
```

Receiver:

```bash
python receiver.py
```

Verified desktop-receiver files are saved to `./received/` by default.

## Sender options

The sender supports **1, 2, or 4 QR codes per displayed image**. The recommended reliable profile uses one large QR per image, 700 Base64 characters per QR, native (unscaled) QR rendering, and a 0.15-second hold. Sender preparation uses a single file pass, fast zlib level 1 compression, and pre-renders QR images once before animation. Startup output reports file preparation and QR-rendering times separately. This is intentionally less dense than the experimental high-capacity profile so a phone camera can decode it more consistently.

```bash
# One large QR — best compatibility, maximum QR size
python sender.py ./file.pdf --lanes 1 --chunk-size 700 --delay 0.15

# Two QR codes side-by-side — intermediate throughput
python sender.py ./file.pdf --lanes 2 --chunk-size 700 --delay 0.25

# Four QR codes in a 2x2 grid — experimental, needs a sharp camera view
python sender.py ./file.pdf --lanes 4 --chunk-size 700 --delay 0.25
```

Options:

- `--lanes 1|2|4`: number of independent QR codes displayed at the same time.
- `--chunk-size 100–2850`: Base64 characters in each QR. Larger chunks mean fewer images but denser QR patterns. Default is 700; increase gradually only after testing scan reliability.
- `--delay SECONDS`: how long each image stays on screen. Default is 0.15 seconds. If any frames are missed, increase to `0.18` or `0.22`; only lower it after confirming every frame is captured.
- `--once`: display the manifest and data frames only once. By default the sender repeats the sequence so missed frames can be recovered.

The 2- and 4-lane modes are experimental and are not recommended when reliability matters. Start with one QR per image. Multi-lane mode makes each QR physically smaller and harder for the camera to decode.

**Capacity versus speed:** increasing chunk size reduces the number of frames, but a dense QR can be harder for a camera to decode. Native-size QR rendering and a moderate chunk size are the default because missed frames cause full-cycle repeats. Increasing delay improves the chance of capture but lowers throughput. Actual speed depends on display refresh, camera frame rate, focus, distance, glare, QR size, and decoder performance. A specific transfer time (for example 10 MB in 45–60 seconds) is a target, not a guarantee; it must be measured on the actual sender and phone.

## Android phone receiver

A native Android receiver is available in `android-receiver/`. It uses CameraX for the live camera preview and the bundled ML Kit QR scanner to read the same manifest and data-frame format.

1. Open `android-receiver` in Android Studio.
2. Let Gradle sync, then connect an Android phone with USB debugging enabled (or use an Android emulator with a camera).
3. Select the `app` run configuration and press **Run**.
4. Grant camera permission and point the phone at the sender's QR window.
5. When all frames arrive and SHA-256 verification passes, tap **Save verified file** and choose a destination.

The app uses Android's Storage Access Framework, so it does not need broad storage permission. A prebuilt APK is not included unless a successful build artifact is published separately.

## Security and limitations

- The receiver needs the manifest before it accepts data frames.
- One active transfer is supported at a time.
- There is no encryption or sender authentication. Anyone who captures all QR frames can reconstruct the file. Do not transfer confidential files unless you add an encryption layer.
- CRC32 detects accidental frame corruption; SHA-256 verifies reconstructed content. Neither provides confidentiality.
- Large transfers can consume substantial memory because the encoded payload is assembled before decompression.
- Camera/display performance has not been validated across all devices.

Transfer remains strictly optical: sender display to receiver camera. No network transport is involved.
