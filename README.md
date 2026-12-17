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

On Fish (the default shell on many CachyOS setups), activate with `source .venv/bin/activate.fish`. On Windows activate with `.venv\\Scripts\\activate`.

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

### High-speed Android optical mode

The high-speed sender displays **four independent QR codes in a 2x2 grid**. Each camera image can therefore deliver up to four chunks. The Android receiver processes every QR code decoded from each camera image. The underlying manifest, CRC32, and SHA-256 checks remain unchanged.

```bash
python sender.py ./file.pdf
```

Default experimental settings are 2,700 Base64 characters per QR, four simultaneous QR lanes, and a 40 ms requested display interval:

```bash
python sender.py ./file.pdf --chunk-size 2700 --lanes 4 --delay 0.04
```

If scanning is unreliable, try a slower/more forgiving setup:

```bash
python sender.py ./file.pdf --chunk-size 1400 --lanes 4 --delay 0.10
python sender.py ./file.pdf --chunk-size 700 --lanes 1 --delay 0.12
```

- `--chunk-size`: Base64 characters in each QR. Larger chunks reduce the number of displayed images but make each QR denser. Valid range: 100–2850.
- `--lanes`: `4` displays a 2x2 QR grid; `1` displays one larger QR per image.
- `--delay`: Requested seconds per displayed image. Actual speed is limited by QR rendering, display refresh, camera frame rate, focus, and ML Kit decoding.
- `--once`: Display the manifest and all data groups once; by default the transfer repeats to recover missed frames.

The 4-lane mode is experimental. A 10 MB / 45–60 second transfer is a performance target, **not a guaranteed or yet device-verified result**. Test with the phone close enough to read all four QR codes sharply, keep the complete 2x2 grid in view, maximize screen brightness, and avoid glare. The existing desktop `receiver.py` is still a single-QR receiver; use the Android app for 4-lane mode.

### Receiver options

```bash
python receiver.py --camera 0 --output-dir ./received
```

Use `--camera 1` for another camera device.

## Tuning

Start around `CHUNK_SIZE = 500–700` and `FRAME_DELAY = 0.2–0.4`. Reduce chunk size for dense QR codes; increase delay if frames are missed. Keep the sender display bright and avoid glare.

## Android phone receiver

A native Android receiver is available in `android-receiver/`. It uses CameraX for the live camera preview and the bundled ML Kit barcode scanner to read the same manifest and data-frame format as the Python sender.

1. Open the `android-receiver` folder in Android Studio.
2. Let Gradle sync, then connect an Android phone with USB debugging enabled (or use an Android emulator with a camera).
3. Select the `app` run configuration and press **Run**.
4. Grant camera permission and point the phone at the sender's QR window.
5. When all frames arrive and SHA-256 verification passes, tap **Save verified file** and choose a destination in the Android file picker.

For the new four-lane high-speed mode, use the default sender command shown above. The Android app scans all QR codes in the 2x2 grid. If your camera cannot reliably decode the dense grid, reduce `--chunk-size` or increase `--delay`.

The app uses Android's Storage Access Framework, so it does not need broad storage permission. The app source is provided; a prebuilt APK is not included yet. Build and install it from Android Studio.

## Security and limitations

- The receiver needs the manifest before it accepts data frames.
- One active transfer is supported at a time.
- There is no encryption or sender authentication. Anyone who captures all QR frames can reconstruct the file. Do not transfer confidential files unless you add an encryption layer.
- CRC32 detects accidental frame corruption; SHA-256 verifies the reconstructed content. Neither provides confidentiality.
- Large transfers can consume substantial memory because the encoded payload is assembled before decompression.
- Camera/display performance has not been validated across all devices.

No application networking code is used during transfer. Camera access is local and used only to decode displayed QR codes.


### Camera compatibility and recommended settings

The recommended default is one large QR code at a time: 1,000 Base64 characters per data frame and a 120 ms requested display interval. This gives each QR substantially more screen area for autofocus and decoding than the experimental 2x2 grid, improving compatibility across mid-range and upper-range Android cameras.

If a phone misses frames, try `--delay 0.18` or `--delay 0.25`. Experimental four-lane mode remains available with `--lanes 4`, but is not the default and is not guaranteed to work on every camera. Keep the complete QR visible, avoid reflections, and let autofocus settle.

The transfer remains strictly optical: sender display to receiver camera. No Wi-Fi, Bluetooth, or internet connection is used for file transfer.
