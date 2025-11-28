# Dual recorder (monitor + microphone)

`dual_recorder.py` captures system playback and microphone input simultaneously
using PipeWire/PulseAudio, mixes both streams in memory, and writes a single
audio file (`.opus` lossy by default, `.wav` uncompressed, or `.flac` lossless).

## Requirements

- Linux with PipeWire or PulseAudio.
- Command-line tools `pactl` and `parec` (commonly in `pulseaudio-utils`).
- `ffmpeg` is required for FLAC or OPUS output.
- Python 3.8 or newer.
- The `rich` library (installed automatically with `pip install .`).

## Basic usage

```bash
python3 dual_recorder.py my_recording.opus
```

If you omit a name, the script generates `recording-YYYYmmdd-HHMMSS.opus` in the
current directory.

If the file name ends with `.opus`, `.wav`, or `.flac` the format is detected
automatically. You can also force it with `--format`.

The script tries to auto-detect:

- The default microphone (`pactl get-default-source`).
- The monitor of the default sink (`<sink>.monitor`).

Press `Ctrl+C` to stop capture, close helper processes, and finalize the file.

While recording, a small real-time meter is shown with approximate monitor and
microphone levels; disable it with `--no-meter` for clean output or terminals
that lack ANSI support.

## Useful options

- `--list-sources` shows available sources (`pactl list short sources`).
- `--mic-source` and `--monitor-source` let you set explicit source names.
- `--sample-rate`, `--channels`, and `--chunk-ms` control format and latency.
- `--flush-interval` (seconds) forces periodic writes to disk to reduce data
  loss on failures.
- `--attenuation` applies a factor (0-1) to each source before mixing to avoid
  clipping.
- `--format {flac,opus,wav}` forces the format even if the extension differs
  (e.g., `--format flac recording` produces `recording.flac`).
- `--no-meter` disables the live level meter.

OPUS uses 48 kHz by default and can be overridden with `--sample-rate`.

## Examples with explicit sources

```bash
# OPUS (default) with custom rate
python3 dual_recorder.py \
  --monitor-source alsa_output.pci-0000_00_1f.3.analog-stereo.monitor \
  --mic-source alsa_input.usb-046d_HD_Webcam_C270-02.mono-fallback \
  --sample-rate 44100 output.opus

# WAV (uncompressed)
python3 dual_recorder.py \
  --monitor-source alsa_output.pci-0000_00_1f.3.analog-stereo.monitor \
  --mic-source alsa_input.usb-046d_HD_Webcam_C270-02.mono-fallback \
  --sample-rate 48000 --channels 2 output.wav

# FLAC (lossless, compressed)
python3 dual_recorder.py \
  --monitor-source alsa_output.pci-0000_00_1f.3.analog-stereo.monitor \
  --mic-source alsa_input.usb-046d_HD_Webcam_C270-02.mono-fallback \
  --format flac output
```

While running, the script mixes PCM blocks in memory and flushes to disk every
so often (default ~1 second), so a sudden stop only risks losing that final
block.
