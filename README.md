# Grabador dual (monitor + micrófono)

`dual_recorder.py` es un script pensado para PipeWire/PulseAudio capaz de
capturar simultáneamente el audio reproducido por el sistema y la entrada del
micrófono, mezclarlos en memoria y guardarlos en un único fichero de audio
(`.opus` por defecto y comprimido con pérdidas, `.wav` sin compresión o
`.flac` sin pérdidas con compresión).

## Requisitos

- Linux con PipeWire o PulseAudio.
- Herramientas de línea de comandos `pactl` y `parec` (normalmente en el
  paquete `pulseaudio-utils`).
- Para generar FLAC u OPUS comprimido hace falta `ffmpeg` (o cualquier paquete que lo
  proporcione en tu distribución).
- Python 3.8 o superior.
- La librería `rich` (se instala automáticamente al hacer `pip install .`).

## Uso básico

```bash
python3 dual_recorder.py mi_grabacion.opus
```

Si no proporcionas un nombre, se creará automáticamente uno con la forma
`recording-YYYYmmdd-HHMMSS.opus` en el directorio actual.

Si el nombre del fichero termina en `.opus`, `.wav` o `.flac` el formato se
detecta de forma automática. También puedes forzarlo con `--format`.

El script intenta detectar automáticamente:

- El micrófono principal (salida de `pactl get-default-source`).
- El monitor del dispositivo de salida (`<sink>.monitor`).

Con `Ctrl+C` se detiene la captura, se cierran los procesos auxiliares y se
finaliza el fichero correctamente.

Mientras la captura está activa se dibuja un pequeño medidor en tiempo real con
los niveles aproximados del monitor y del micrófono; se puede desactivar con
`--no-meter` si prefieres una salida limpia o tu terminal no soporta secuencias
ANSI.

## Opciones útiles

- `--list-sources` muestra las fuentes disponibles (`pactl list short sources`).
- `--mic-source` y `--monitor-source` permiten fijar nombres concretos.
- `--sample-rate`, `--channels` y `--chunk-ms` ajustan formato y latencia.
- `--flush-interval` (segundos) controla cada cuánto se fuerza la escritura en
  disco para minimizar la pérdida de audio ante fallos.
- `--attenuation` aplica un factor (0-1) a cada fuente antes de la suma para
  evitar saturación.
- `--format {flac,opus,wav}` fuerza el formato aunque la extensión sea distinta
  (p. ej., `--format flac grabacion` genera `grabacion.flac`).
- `--no-meter` deshabilita el medidor en vivo de niveles de entrada.

El formato OPUS usa 48 kHz por defecto y se puede sobrescribir con
`--sample-rate`.

Ejemplo especificando fuentes:

```bash
# OPUS (por defecto) con rate personalizado
python3 dual_recorder.py \
  --monitor-source alsa_output.pci-0000_00_1f.3.analog-stereo.monitor \
  --mic-source alsa_input.usb-046d_HD_Webcam_C270-02.mono-fallback \
  --sample-rate 44100 salida.opus

# WAV sin comprimir
python3 dual_recorder.py \
  --monitor-source alsa_output.pci-0000_00_1f.3.analog-stereo.monitor \
  --mic-source alsa_input.usb-046d_HD_Webcam_C270-02.mono-fallback \
  --sample-rate 48000 --channels 2 salida.wav

# FLAC comprimido sin pérdidas
python3 dual_recorder.py \
  --monitor-source alsa_output.pci-0000_00_1f.3.analog-stereo.monitor \
  --mic-source alsa_input.usb-046d_HD_Webcam_C270-02.mono-fallback \
  --format flac salida
```

Mientras se ejecuta, el script mezcla bloques de PCM en memoria y fuerza la
escritura del fichero cada cierto número de cuadros (por defecto, ~1 segundo),
por lo que un corte inesperado deja como mucho ese último bloque sin grabar.
