#!/usr/bin/env python3
"""Record system playback and microphone audio into a single audio file.

This utility relies on PulseAudio/PipeWire's ``parec`` command to capture
raw PCM data from two independent sources (typically your default microphone
and the monitor stream of your default sink). Both streams are mixed in
software so that the resulting file contains everything you hear together
with the microphone input. Output can be stored as OPUS (por defecto,
comprimido con pérdidas), WAV (sin compresión) o FLAC (sin pérdidas y con
compresión) sin necesidad de pasos extra.
"""

from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
import wave
from array import array
from pathlib import Path
from typing import BinaryIO, Optional

try:  # Rich ofrece el medidor en vivo pero el código funciona sin él
    from rich.console import Console
    from rich.live import Live
except ImportError:  # pragma: no cover - ejecución sin dependencia
    Console = None
    Live = None

CHUNK_DEFAULT_MS = 50
DEFAULT_SAMPLE_RATE = 48000
DEFAULT_CHANNELS = 2
DEFAULT_ATTENUATION = 0.5
DEFAULT_OUTPUT_PREFIX = "recording"
DEFAULT_FORMAT = "opus"
SUPPORTED_FORMATS = {"wav", "flac", DEFAULT_FORMAT}
FORMAT_DEFAULT_SAMPLE_RATES = {DEFAULT_FORMAT: 48000}


def ensure_tool(name: str) -> None:
    if shutil.which(name) is None:
        raise SystemExit(
            f"No se encuentra '{name}'. Instala el paquete de PulseAudio/PipeWire correspondiente."  # noqa: E501
        )


def run_command_output(args: list[str]) -> str:
    try:
        proc = subprocess.run(args, check=True, capture_output=True, text=True)
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        raise RuntimeError(f"Error al ejecutar {' '.join(args)}: {exc}") from exc
    return proc.stdout.strip()


def detect_monitor_source() -> Optional[str]:
    try:
        sink = run_command_output(["pactl", "get-default-sink"]).strip()
    except RuntimeError:
        return None
    return f"{sink}.monitor" if sink else None


def detect_mic_source() -> Optional[str]:
    try:
        source = run_command_output(["pactl", "get-default-source"]).strip()
    except RuntimeError:
        return None
    return source or None


def list_sources() -> None:
    try:
        output = run_command_output(["pactl", "list", "short", "sources"])
    except RuntimeError as exc:
        raise SystemExit(str(exc))
    print(output)


def start_parec(source: str, rate: int, channels: int, latency_ms: int) -> subprocess.Popen:
    cmd = [
        "parec",
        "-d",
        source,
        "--format=s16le",
        "--rate",
        str(rate),
        "--channels",
        str(channels),
        "--latency-msec",
        str(latency_ms),
    ]
    return subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
    )


def _drain_stderr(label: str, pipe: Optional[BinaryIO]) -> None:
    if pipe is None:
        return
    for line in iter(pipe.readline, b""):
        decoded = line.decode(errors="replace").rstrip()
        if decoded:
            print(f"[{label}] {decoded}", file=sys.stderr)


def read_chunk(stream: BinaryIO, size: int) -> bytes:
    data = bytearray()
    remaining = size
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            break
        data.extend(chunk)
        remaining -= len(chunk)
    if not data:
        return b""
    if len(data) < size:
        data.extend(b"\x00" * (size - len(data)))
    return bytes(data)


def mix_chunks(a: bytes, b: bytes, attenuation: float) -> bytes:
    arr_a = array("h")
    arr_b = array("h")
    arr_a.frombytes(a)
    arr_b.frombytes(b)
    limit = min(len(arr_a), len(arr_b))
    for idx in range(limit):
        sample = int(arr_a[idx] * attenuation + arr_b[idx] * attenuation)
        if sample > 32767:
            sample = 32767
        elif sample < -32768:
            sample = -32768
        arr_a[idx] = sample
    return arr_a.tobytes()


def default_output_name() -> str:
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    return f"{DEFAULT_OUTPUT_PREFIX}-{timestamp}.{DEFAULT_FORMAT}"


def chunk_level(chunk: bytes) -> float:
    if not chunk:
        return 0.0
    arr = array("h")
    arr.frombytes(chunk)
    if not arr:
        return 0.0
    peak = max(abs(sample) for sample in arr)
    return min(peak / 32768.0, 1.0)


class LevelMeter:
    def __init__(self, enabled: bool):
        self.enabled = bool(enabled and Console is not None and Live is not None)
        self.live: Optional[Live] = None
        self.console: Optional[Console] = None

    def __enter__(self) -> "LevelMeter":
        if self.enabled:
            self.console = Console(stderr=True)
            self.live = Live(
                self._render(0.0, 0.0),
                console=self.console,
                refresh_per_second=20,
            )
            self.live.__enter__()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self.enabled and self.live is not None:
            self.live.__exit__(exc_type, exc, tb)

    def update(self, mic_level: float, monitor_level: float) -> None:
        if not self.enabled or self.live is None:
            return
        self.live.update(self._render(mic_level, monitor_level))

    def _render(self, mic_level: float, monitor_level: float) -> str:
        monitor_line = self._line("Monitor", monitor_level)
        mic_line = self._line("Mic", mic_level)
        return f"{monitor_line}\n{mic_line}"

    def _line(self, label: str, level: float) -> str:
        color = self._color(level)
        icon = "🎧" if label.lower().startswith("monitor") else "🎙"
        bar = self._bar(level, color)
        return f"{icon} [bold {color}]{label:<7}[/] {bar} {level * 100:5.1f}%"

    def _bar(self, level: float, color: str, width: int = 28) -> str:
        clamped = max(0.0, min(1.0, level))
        filled = int(round(clamped * width))
        filled_seg = f"[{color}]{'█' * filled}[/]" if filled else ""
        empty_seg = "·" * (width - filled)
        return f"|{filled_seg}{empty_seg}|"

    def _color(self, level: float) -> str:
        if level < 0.5:
            return "green3"
        if level < 0.8:
            return "yellow3"
        return "red3"


class AudioSink:
    def write(self, data: bytes) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def flush(self) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def close(self) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def __enter__(self) -> "AudioSink":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


class WavSink(AudioSink):
    def __init__(self, path: Path, sample_rate: int, channels: int):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.raw_file = open(path, "wb")
        self.wav_file = wave.open(self.raw_file, "wb")
        self.wav_file.setnchannels(channels)
        self.wav_file.setsampwidth(2)
        self.wav_file.setframerate(sample_rate)

    def write(self, data: bytes) -> None:
        self.wav_file.writeframes(data)

    def flush(self) -> None:
        self.raw_file.flush()
        os.fsync(self.raw_file.fileno())

    def close(self) -> None:
        try:
            self.wav_file.close()
        finally:
            self.raw_file.close()


FFMPEG_CODECS = {
    "flac": ["-acodec", "flac"],
    "opus": ["-acodec", "libopus"],
}


class FfmpegSink(AudioSink):
    def __init__(self, path: Path, sample_rate: int, channels: int, fmt: str):
        ensure_tool("ffmpeg")
        path.parent.mkdir(parents=True, exist_ok=True)
        codec_flags = FFMPEG_CODECS[fmt]
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-hide_banner",
            "-f",
            "s16le",
            "-ac",
            str(channels),
            "-ar",
            str(sample_rate),
            "-i",
            "pipe:0",
            *codec_flags,
            str(path),
        ]
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            bufsize=0,
            start_new_session=True,
        )
        if self.proc.stdin is None:
            raise RuntimeError("No se pudo abrir stdin para ffmpeg")
        self.stdin = self.proc.stdin
        self.stderr = self.proc.stderr
        self._closed = False

    def write(self, data: bytes) -> None:
        try:
            self.stdin.write(data)
        except BrokenPipeError as exc:  # pragma: no cover - runtime guard
            raise RuntimeError("ffmpeg dejó de aceptar datos") from exc

    def flush(self) -> None:
        if not self._closed:
            self.stdin.flush()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.stdin.flush()
        self.stdin.close()
        stderr = b""
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        if self.stderr is not None:
            try:
                stderr = self.stderr.read()
            except OSError:
                stderr = b""
        if self.proc.returncode != 0:
            message = stderr.decode(errors="replace").strip() or "ffmpeg falló"
            raise RuntimeError(message)


def determine_format(path: Path, explicit: Optional[str]) -> str:
    if explicit:
        return explicit.lower()
    suffix = path.suffix.lower().lstrip(".")
    if suffix in SUPPORTED_FORMATS:
        return suffix
    return DEFAULT_FORMAT


def normalize_output_path(path: Path, fmt: str, forced: bool) -> Path:
    suffix = path.suffix.lower().lstrip(".")
    if not suffix or (forced and suffix != fmt):
        return path.with_suffix(f".{fmt}")
    return path


def create_sink(path: Path, fmt: str, sample_rate: int, channels: int) -> AudioSink:
    if fmt == "wav":
        return WavSink(path, sample_rate, channels)
    if fmt in FFMPEG_CODECS:
        return FfmpegSink(path, sample_rate, channels, fmt)
    raise ValueError(f"Formato no soportado: {fmt}")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "output",
        nargs="?",
        default=None,
        help="Ruta del fichero de salida (por defecto recording-YYYYmmdd-HHMMSS.opus)",
    )
    parser.add_argument(
        "--mic-source",
        help="Fuente PulseAudio/PipeWire del micrófono (pactl list short sources)",
    )
    parser.add_argument(
        "--monitor-source",
        help="Fuente monitor del audio del sistema (normalmente <sink>.monitor)",
    )
    parser.add_argument(
        "--sample-rate",
        type=int,
        default=None,
        help="Frecuencia de muestreo (Hz, por defecto 48000 para opus)",
    )
    parser.add_argument(
        "--channels",
        type=int,
        default=DEFAULT_CHANNELS,
        help="Número de canales por fuente (1=mono, 2=stereo)",
    )
    parser.add_argument(
        "--chunk-ms",
        type=int,
        default=CHUNK_DEFAULT_MS,
        help="Duración del bloque de mezclado en milisegundos",
    )
    parser.add_argument(
        "--attenuation",
        type=float,
        default=DEFAULT_ATTENUATION,
        help="Factor aplicado a cada fuente antes de sumarlas (0-1)",
    )
    parser.add_argument(
        "--flush-interval",
        type=float,
        default=1.0,
        help="Segundos entre vaciados forzados del fichero (0 = en cada bloque)",
    )
    parser.add_argument(
        "--list-sources",
        action="store_true",
        help="Mostrar las fuentes disponibles y salir",
    )
    parser.add_argument(
        "--format",
        choices=sorted(SUPPORTED_FORMATS),
        help="Forzar formato de salida (se infiere por la extensión si no se indica)",
    )
    parser.add_argument(
        "--no-meter",
        action="store_true",
        help="Desactiva el medidor en tiempo real de niveles de audio",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if args.list_sources:
        ensure_tool("pactl")
        list_sources()
        return 0

    ensure_tool("parec")
    ensure_tool("pactl")

    monitor = args.monitor_source or detect_monitor_source()
    mic = args.mic_source or detect_mic_source()

    if not monitor:
        print("No se pudo detectar la fuente monitor. Usa --monitor-source.", file=sys.stderr)
        return 1
    if not mic:
        print("No se pudo detectar la fuente de micrófono. Usa --mic-source.", file=sys.stderr)
        return 1

    output_value = args.output or default_output_name()
    output_path = Path(output_value).expanduser().resolve()
    fmt = determine_format(output_path, args.format)
    output_path = normalize_output_path(output_path, fmt, args.format is not None)

    sample_rate = args.sample_rate or FORMAT_DEFAULT_SAMPLE_RATES.get(fmt, DEFAULT_SAMPLE_RATE)

    chunk_frames = max(int(sample_rate * args.chunk_ms / 1000), 1)
    bytes_per_frame = args.channels * 2
    chunk_bytes = chunk_frames * bytes_per_frame
    attenuation = max(0.0, min(1.0, args.attenuation))

    stop = False

    def handle_signal(signum, _frame):
        nonlocal stop
        stop = True
        print(f"Señal {signum} recibida, cerrando...", file=sys.stderr)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    monitor_proc = start_parec(monitor, sample_rate, args.channels, args.chunk_ms)
    mic_proc = start_parec(mic, sample_rate, args.channels, args.chunk_ms)

    import threading

    threading.Thread(target=_drain_stderr, args=("monitor", monitor_proc.stderr), daemon=True).start()
    threading.Thread(target=_drain_stderr, args=("microfono", mic_proc.stderr), daemon=True).start()

    monitor_stream = monitor_proc.stdout
    mic_stream = mic_proc.stdout
    if monitor_stream is None or mic_stream is None:
        raise RuntimeError("No se pudo leer audio desde parec")

    flush_frames = int(sample_rate * args.flush_interval) if args.flush_interval > 0 else chunk_frames

    frames_since_flush = 0
    total_frames = 0

    start_time = time.time()

    meter_enabled = not args.no_meter and sys.stderr.isatty()

    with LevelMeter(enabled=meter_enabled) as meter:
        with create_sink(output_path, fmt, sample_rate, args.channels) as sink:
            print(
                f"Grabando en {output_path} ({fmt.upper()}) usando mic='{mic}' y monitor='{monitor}'.",
                file=sys.stderr,
            )

            while not stop:
                monitor_chunk = read_chunk(monitor_stream, chunk_bytes)
                mic_chunk = read_chunk(mic_stream, chunk_bytes)
                if not monitor_chunk and not mic_chunk:
                    break
                if len(monitor_chunk) != len(mic_chunk):
                    if not monitor_chunk:
                        monitor_chunk = b"\x00" * len(mic_chunk)
                    elif not mic_chunk:
                        mic_chunk = b"\x00" * len(monitor_chunk)
                meter.update(chunk_level(mic_chunk), chunk_level(monitor_chunk))
                mixed = mix_chunks(monitor_chunk, mic_chunk, attenuation)
                sink.write(mixed)
                total_frames += chunk_frames
                frames_since_flush += chunk_frames
                if frames_since_flush >= flush_frames:
                    sink.flush()
                    frames_since_flush = 0
            if frames_since_flush:
                sink.flush()

    stop = True
    for proc in (monitor_proc, mic_proc):
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()

    duration = total_frames / float(sample_rate)
    elapsed = time.time() - start_time
    print(
        f"Grabación finalizada ({duration:.1f}s en {elapsed:.1f}s reales). Fichero: {output_path}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
