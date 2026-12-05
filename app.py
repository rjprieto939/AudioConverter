# -*- coding: utf-8 -*-
"""
AudioConverter
==============
Aplicación de escritorio para Windows que convierte enlaces de video en línea
a audio de alta calidad (MP3, M4A, WAV) y elimina automáticamente los
segmentos patrocinados, intros/outros promocionales y recordatorios de
suscripción mediante SponsorBlock.

Motor:  yt-dlp (descarga + post-procesado)
FFmpeg: imageio-ffmpeg (binario empaquetado dentro del .exe)
GUI:    CustomTkinter (modo oscuro)
"""

from __future__ import annotations

import os
import queue
import re
import subprocess
import sys
import threading
from pathlib import Path

# ---------------------------------------------------------------------------
# 1) Ajustes de entorno que DEBEN ejecutarse antes de importar yt-dlp
# ---------------------------------------------------------------------------

# Con PyInstaller --windowed no existe consola: sys.stdout / sys.stderr son
# None y cualquier print() de una librería provocaría un fallo. Los
# redirigimos a "nulo".
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

# En Windows, cada subproceso de consola (ffmpeg) abriría una ventana negra de
# cmd.exe. Forzamos CREATE_NO_WINDOW en TODOS los subprocesos, incluidos los
# que lanza yt-dlp internamente.
if sys.platform == "win32":
    CREATE_NO_WINDOW = 0x08000000
    _original_popen_init = subprocess.Popen.__init__

    def _popen_init_no_window(self, *args, **kwargs):
        kwargs["creationflags"] = (kwargs.get("creationflags") or 0) | CREATE_NO_WINDOW
        if kwargs.get("startupinfo") is None:
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 0  # SW_HIDE
            kwargs["startupinfo"] = startupinfo
        _original_popen_init(self, *args, **kwargs)

    subprocess.Popen.__init__ = _popen_init_no_window

import customtkinter as ctk  # noqa: E402
import imageio_ffmpeg  # noqa: E402
import yt_dlp  # noqa: E402
from tkinter import filedialog, TclError  # noqa: E402
from yt_dlp.postprocessor.ffmpeg import FFmpegPostProcessor  # noqa: E402
from yt_dlp.utils import DownloadError, PostProcessingError  # noqa: E402

APP_NAME = "AudioConverter"
APP_VERSION = "1.0.0"
FORMATS = ["MP3", "M4A", "WAV"]
QUALITIES = ["128 kbps", "192 kbps", "320 kbps"]


# ---------------------------------------------------------------------------
# 2) FFmpeg empaquetado
# ---------------------------------------------------------------------------

def get_ffmpeg_path() -> str | None:
    """Devuelve la ruta del ffmpeg incluido por imageio-ffmpeg (dentro del .exe)."""
    try:
        path = imageio_ffmpeg.get_ffmpeg_exe()
        return path if path and os.path.isfile(path) else None
    except Exception:
        return None


# imageio-ffmpeg incluye ffmpeg pero NO ffprobe. yt-dlp usa ffprobe para leer
# la duración real del archivo antes de recortar los segmentos de SponsorBlock.
# Este parche obtiene esos mismos datos leyendo la salida de "ffmpeg -i".
_original_get_metadata_object = FFmpegPostProcessor.get_metadata_object
_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)")
_INPUT_RE = re.compile(r"Input #0,\s*([^,]+(?:,[^,\s]+)*?),\s*from")
_STREAM_RE = re.compile(r"Stream #0:\d+.*?:\s*(Audio|Video|Subtitle|Data):\s*([A-Za-z0-9_]+)")


def _get_metadata_object_with_fallback(self, path, opts=[]):  # noqa: B006
    if self.probe_available and self.probe_basename == "ffprobe":
        return _original_get_metadata_object(self, path, opts)
    if not self.available:
        raise PostProcessingError("No se encontró ffmpeg.")

    cmd = [self.executable, "-hide_banner", "-i", self._ffmpeg_filename_argument(path)]
    proc = subprocess.run(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    output = proc.stderr or ""

    fmt: dict = {}
    match = _DURATION_RE.search(output)
    if match:
        hours, minutes, seconds = match.groups()
        fmt["duration"] = str(int(hours) * 3600 + int(minutes) * 60 + float(seconds))
    match = _INPUT_RE.search(output)
    if match:
        fmt["format_name"] = match.group(1).strip()

    streams = [
        {"codec_type": kind.lower(), "codec_name": codec.lower()}
        for kind, codec in _STREAM_RE.findall(output)
    ]
    return {"format": fmt, "streams": streams}


FFmpegPostProcessor.get_metadata_object = _get_metadata_object_with_fallback


# ---------------------------------------------------------------------------
# 3) Utilidades de Windows
# ---------------------------------------------------------------------------

def get_downloads_folder() -> str:
    """Carpeta Descargas real del usuario (respeta si fue movida a otra unidad)."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            from uuid import UUID

            class GUID(ctypes.Structure):
                _fields_ = [
                    ("Data1", wintypes.DWORD),
                    ("Data2", wintypes.WORD),
                    ("Data3", wintypes.WORD),
                    ("Data4", ctypes.c_ubyte * 8),
                ]

            folder_id = UUID("{374DE290-123F-4565-9164-39C4925E467B}")  # FOLDERID_Downloads
            guid = GUID()
            ctypes.memmove(ctypes.byref(guid), folder_id.bytes_le, ctypes.sizeof(guid))
            path_ptr = ctypes.c_wchar_p()
            result = ctypes.windll.shell32.SHGetKnownFolderPath(
                ctypes.byref(guid), 0, None, ctypes.byref(path_ptr)
            )
            if result == 0 and path_ptr.value:
                folder = path_ptr.value
                ctypes.windll.ole32.CoTaskMemFree(path_ptr)
                return folder
        except Exception:
            pass
    return str(Path.home() / "Downloads")


def open_in_explorer(folder: str, file_path: str | None = None) -> None:
    """Abre la carpeta en el Explorador; si hay archivo, lo deja seleccionado."""
    try:
        if sys.platform == "win32":
            if file_path and os.path.isfile(file_path):
                subprocess.Popen(["explorer", "/select,", os.path.normpath(file_path)])
            else:
                os.startfile(folder)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", folder])
        else:
            subprocess.Popen(["xdg-open", folder])
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 4) Motor de conversión (se ejecuta en un hilo secundario)
# ---------------------------------------------------------------------------

class CancelledByUser(Exception):
    """Se lanza desde los hooks de progreso cuando el usuario pulsa Cancelar."""


class QuietLogger:
    """Logger para yt-dlp: no escribe en consola, reenvía avisos a la GUI."""

    def __init__(self, emit):
        self.emit = emit

    def debug(self, msg):
        pass

    def info(self, msg):
        pass

    def warning(self, msg):
        if "SponsorBlock" in msg:
            self.emit("status", "Aviso SponsorBlock: " + msg.split("] ")[-1][:120])

    def error(self, msg):
        pass


class AudioConverterEngine:
    """
    Descarga el mejor audio disponible y lo convierte con ffmpeg.

    El progreso se reparte así:
      0 % - 85 %  descarga del audio
      85 % - 100 % post-procesado (conversión, recorte de anuncios, metadatos)
    """

    DOWNLOAD_WEIGHT = 85.0

    def __init__(self, events: "queue.Queue[tuple]"):
        self.events = events
        self.cancel_event = threading.Event()
        self.final_path: str | None = None

    # -- comunicación con la GUI (thread-safe mediante una cola) --
    def emit(self, kind: str, *payload) -> None:
        self.events.put((kind, *payload))

    # -- opciones de yt-dlp --
    def build_options(self, url: str, audio_format: str, quality: str, out_dir: str, ffmpeg: str) -> dict:
        codec = audio_format.lower()  # mp3 | m4a | wav
        bitrate = quality.split()[0]  # "320 kbps" -> "320"

        argv = [
            "--ignore-config",
            "--no-playlist",
            "--format", "bestaudio/best",
            "--extract-audio",
            "--audio-format", codec,
            "--audio-quality", bitrate if codec != "wav" else "0",
            # Elimina anuncios, patrocinios, intros/outros promocionales, etc.
            "--sponsorblock-remove", "all",
            "--embed-metadata",
            "--windows-filenames",
            "--ffmpeg-location", ffmpeg,
            "--output", os.path.join(out_dir, "%(title).180B.%(ext)s"),
            url,
        ]
        # parse_options traduce los argumentos de línea de comandos al
        # diccionario equivalente de la API de Python. Es la forma fiable de
        # activar SponsorBlock: en la API, 'sponsorblock_remove' por sí solo no
        # hace nada; lo que funciona son los post-procesadores 'SponsorBlock' y
        # 'ModifyChapters' que parse_options genera a partir de esa opción.
        opts = yt_dlp.parse_options(argv).ydl_opts
        opts.update(
            {
                "sponsorblock_remove": ["all"],
                "quiet": True,
                "no_warnings": False,
                "noprogress": True,
                "logger": QuietLogger(self.emit),
                "progress_hooks": [self._progress_hook],
                "postprocessor_hooks": [self._postprocessor_hook],
                "overwrites": True,
                "retries": 10,
                "fragment_retries": 10,
                "concurrent_fragment_downloads": 4,
            }
        )
        return opts

    # -- hooks de progreso --
    def _progress_hook(self, d: dict) -> None:
        if self.cancel_event.is_set():
            raise CancelledByUser()

        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            if total:
                pct = min(done / total, 1.0) * self.DOWNLOAD_WEIGHT
            elif d.get("fragment_count"):
                pct = (d.get("fragment_index", 0) / d["fragment_count"]) * self.DOWNLOAD_WEIGHT
            else:
                pct = None

            speed = d.get("speed")
            eta = d.get("eta")
            parts = ["Descargando audio"]
            if speed:
                parts.append(f"{speed / 1_048_576:.1f} MB/s")
            if eta is not None:
                parts.append(f"quedan {int(eta)} s")
            self.emit("progress", pct, " · ".join(parts))
        elif status == "finished":
            self.emit("progress", self.DOWNLOAD_WEIGHT, "Descarga completa. Procesando audio…")

    def _postprocessor_hook(self, d: dict) -> None:
        if self.cancel_event.is_set():
            raise CancelledByUser()

        names = {
            "SponsorBlock": "Buscando anuncios y patrocinios (SponsorBlock)…",
            "ExtractAudio": "Convirtiendo audio con FFmpeg…",
            "ModifyChapters": "Eliminando segmentos patrocinados…",
            "Metadata": "Escribiendo metadatos…",
            "MoveFiles": "Guardando archivo…",
        }
        pp = d.get("postprocessor", "")
        status = d.get("status")
        steps = list(names)
        if status == "started":
            index = steps.index(pp) if pp in steps else 0
            pct = self.DOWNLOAD_WEIGHT + (100 - self.DOWNLOAD_WEIGHT) * index / len(steps)
            self.emit("progress", pct, names.get(pp, "Procesando…"))
        elif status == "finished":
            filepath = (d.get("info_dict") or {}).get("filepath")
            if filepath:
                self.final_path = filepath

    # -- ejecución --
    def run(self, url: str, audio_format: str, quality: str, out_dir: str) -> None:
        try:
            ffmpeg = get_ffmpeg_path()
            if not ffmpeg:
                raise RuntimeError("No se pudo cargar FFmpeg integrado.")

            os.makedirs(out_dir, exist_ok=True)
            self.emit("progress", 0, "Obteniendo información del enlace…")
            opts = self.build_options(url, audio_format, quality, out_dir, ffmpeg)

            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)

            if info and not self.final_path:
                downloads = info.get("requested_downloads") or []
                if downloads:
                    self.final_path = downloads[-1].get("filepath")

            title = (info or {}).get("title") or "audio"
            self.emit("done", self.final_path, title)

        except CancelledByUser:
            self.emit("cancelled")
        except DownloadError as exc:
            if self.cancel_event.is_set():
                self.emit("cancelled")
            else:
                self.emit("error", self._friendly_error(str(exc)))
        except Exception as exc:  # noqa: BLE001
            if self.cancel_event.is_set():
                self.emit("cancelled")
            else:
                self.emit("error", self._friendly_error(str(exc)))

    @staticmethod
    def _friendly_error(message: str) -> str:
        message = re.sub(r"\x1b\[[0-9;]*m", "", message).replace("ERROR: ", "").strip()
        lower = message.lower()
        if "unsupported url" in lower:
            return "El enlace no es compatible o no es un video válido."
        if "private video" in lower or "sign in" in lower:
            return "El video es privado o requiere iniciar sesión."
        if "unable to download" in lower or "urlopen error" in lower or "getaddrinfo" in lower:
            return "No se pudo conectar. Revisa tu conexión a Internet.\n\n" + message[:300]
        return message[:500] or "Error desconocido."


# ---------------------------------------------------------------------------
# 5) Interfaz gráfica
# ---------------------------------------------------------------------------

class AudioConverterApp(ctk.CTk):
    ACCENT = "#3B82F6"
    ACCENT_HOVER = "#2563EB"
    SUCCESS = "#22C55E"
    ERROR = "#EF4444"
    MUTED = "#9CA3AF"
    CARD = "#1F2937"
    BG = "#111827"

    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title(f"{APP_NAME}  ·  v{APP_VERSION}")
        self.geometry("640x560")
        self.minsize(560, 540)
        self.configure(fg_color=self.BG)

        self.events: "queue.Queue[tuple]" = queue.Queue()
        self.engine: AudioConverterEngine | None = None
        self.worker: threading.Thread | None = None
        self.output_dir = get_downloads_folder()
        self.last_file: str | None = None

        self._build_ui()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll_events)

    # -- construcción de la interfaz --
    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, padx=24, pady=(22, 6), sticky="ew")
        ctk.CTkLabel(
            header, text="🎵  Audio Converter", font=ctk.CTkFont(size=24, weight="bold")
        ).pack(anchor="w")
        ctk.CTkLabel(
            header,
            text="Convierte videos en línea a audio de alta calidad, sin anuncios ni patrocinios.",
            font=ctk.CTkFont(size=13),
            text_color=self.MUTED,
        ).pack(anchor="w", pady=(2, 0))

        card = ctk.CTkFrame(self, corner_radius=16, fg_color=self.CARD)
        card.grid(row=1, column=0, padx=24, pady=12, sticky="nsew")
        card.grid_columnconfigure(0, weight=1)
        card.grid_columnconfigure(1, weight=1)

        # URL
        ctk.CTkLabel(card, text="Enlace del video", font=ctk.CTkFont(size=13, weight="bold")).grid(
            row=0, column=0, columnspan=2, padx=20, pady=(18, 6), sticky="w"
        )
        url_row = ctk.CTkFrame(card, fg_color="transparent")
        url_row.grid(row=1, column=0, columnspan=2, padx=20, sticky="ew")
        url_row.grid_columnconfigure(0, weight=1)
        self.url_entry = ctk.CTkEntry(
            url_row,
            placeholder_text="https://www.youtube.com/watch?v=…",
            height=40,
            corner_radius=10,
        )
        self.url_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.url_entry.bind("<Return>", lambda _e: self._start())
        self.paste_btn = ctk.CTkButton(
            url_row, text="📋 Pegar", width=100, height=40, corner_radius=10, command=self._paste_url
        )
        self.paste_btn.grid(row=0, column=1)

        # Formato y calidad
        ctk.CTkLabel(card, text="Formato", font=ctk.CTkFont(size=13, weight="bold")).grid(
            row=2, column=0, padx=20, pady=(18, 6), sticky="w"
        )
        ctk.CTkLabel(card, text="Calidad", font=ctk.CTkFont(size=13, weight="bold")).grid(
            row=2, column=1, padx=20, pady=(18, 6), sticky="w"
        )
        self.format_var = ctk.StringVar(value="MP3")
        self.format_selector = ctk.CTkSegmentedButton(
            card, values=FORMATS, variable=self.format_var, height=36, command=self._on_format_change
        )
        self.format_selector.grid(row=3, column=0, padx=20, sticky="ew")
        self.quality_var = ctk.StringVar(value="320 kbps")
        self.quality_selector = ctk.CTkSegmentedButton(
            card, values=QUALITIES, variable=self.quality_var, height=36
        )
        self.quality_selector.grid(row=3, column=1, padx=20, sticky="ew")
        self.format_hint = ctk.CTkLabel(
            card, text="", font=ctk.CTkFont(size=11), text_color=self.MUTED
        )
        self.format_hint.grid(row=4, column=0, columnspan=2, padx=20, pady=(4, 0), sticky="w")

        # Carpeta de destino
        ctk.CTkLabel(card, text="Guardar en", font=ctk.CTkFont(size=13, weight="bold")).grid(
            row=5, column=0, columnspan=2, padx=20, pady=(14, 6), sticky="w"
        )
        folder_row = ctk.CTkFrame(card, fg_color="transparent")
        folder_row.grid(row=6, column=0, columnspan=2, padx=20, pady=(0, 20), sticky="ew")
        folder_row.grid_columnconfigure(0, weight=1)
        self.folder_label = ctk.CTkEntry(folder_row, height=36, corner_radius=10)
        self.folder_label.insert(0, self.output_dir)
        self.folder_label.configure(state="disabled")
        self.folder_label.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.folder_btn = ctk.CTkButton(
            folder_row,
            text="📁 Cambiar",
            width=100,
            height=36,
            corner_radius=10,
            fg_color="#374151",
            hover_color="#4B5563",
            command=self._choose_folder,
        )
        self.folder_btn.grid(row=0, column=1)

        # Botones de acción
        actions = ctk.CTkFrame(self, fg_color="transparent")
        actions.grid(row=2, column=0, padx=24, pady=(4, 8), sticky="ew")
        actions.grid_columnconfigure(0, weight=1)
        self.convert_btn = ctk.CTkButton(
            actions,
            text="⬇  Convertir a audio",
            height=46,
            corner_radius=12,
            font=ctk.CTkFont(size=15, weight="bold"),
            fg_color=self.ACCENT,
            hover_color=self.ACCENT_HOVER,
            command=self._start,
        )
        self.convert_btn.grid(row=0, column=0, sticky="ew")
        self.cancel_btn = ctk.CTkButton(
            actions,
            text="Cancelar",
            width=110,
            height=46,
            corner_radius=12,
            fg_color="#374151",
            hover_color="#4B5563",
            state="disabled",
            command=self._cancel,
        )
        self.cancel_btn.grid(row=0, column=1, padx=(8, 0))

        # Progreso
        progress_frame = ctk.CTkFrame(self, fg_color="transparent")
        progress_frame.grid(row=3, column=0, padx=24, pady=(6, 4), sticky="ew")
        progress_frame.grid_columnconfigure(0, weight=1)
        self.progress = ctk.CTkProgressBar(progress_frame, height=14, corner_radius=7)
        self.progress.set(0)
        self.progress.grid(row=0, column=0, sticky="ew")
        self.percent_label = ctk.CTkLabel(
            progress_frame, text="0 %", width=52, font=ctk.CTkFont(size=13, weight="bold")
        )
        self.percent_label.grid(row=0, column=1, padx=(10, 0))
        self.status_label = ctk.CTkLabel(
            self, text="Listo. Pega un enlace para comenzar.", text_color=self.MUTED, anchor="w",
            wraplength=580, justify="left",
        )
        self.status_label.grid(row=4, column=0, padx=24, pady=(2, 4), sticky="ew")

        self.open_btn = ctk.CTkButton(
            self,
            text="📂 Abrir carpeta",
            height=38,
            corner_radius=10,
            fg_color=self.SUCCESS,
            hover_color="#16A34A",
            text_color="#0B1220",
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self._open_folder,
        )
        # Se muestra solo al terminar.

        self._on_format_change("MP3")

    # -- acciones de la interfaz --
    def _paste_url(self) -> None:
        try:
            text = self.clipboard_get().strip()
        except TclError:
            text = ""
        if not text:
            self._set_status("El portapapeles está vacío.", self.ERROR)
            return
        self.url_entry.delete(0, "end")
        self.url_entry.insert(0, text)
        self._set_status("Enlace pegado. Pulsa «Convertir a audio».", self.MUTED)

    def _choose_folder(self) -> None:
        folder = filedialog.askdirectory(initialdir=self.output_dir, title="Elige la carpeta de guardado")
        if folder:
            self.output_dir = os.path.normpath(folder)
            self.folder_label.configure(state="normal")
            self.folder_label.delete(0, "end")
            self.folder_label.insert(0, self.output_dir)
            self.folder_label.configure(state="disabled")

    def _on_format_change(self, value: str) -> None:
        if value == "WAV":
            self.quality_selector.configure(state="disabled")
            self.format_hint.configure(text="WAV es sin pérdida (PCM 16 bits): no usa bitrate y ocupa más espacio.")
        elif value == "M4A":
            self.quality_selector.configure(state="normal")
            self.format_hint.configure(
                text="M4A (AAC): si el original ya es AAC se copia sin recomprimir para no perder calidad."
            )
        else:
            self.quality_selector.configure(state="normal")
            self.format_hint.configure(text="MP3: máxima compatibilidad. 320 kbps = máxima calidad.")

    def _start(self) -> None:
        if self.worker and self.worker.is_alive():
            return
        url = self.url_entry.get().strip()
        if not re.match(r"^https?://", url, re.IGNORECASE):
            self._set_status("Introduce un enlace válido que empiece por http:// o https://", self.ERROR)
            return

        self.last_file = None
        self.open_btn.grid_forget()
        self._set_busy(True)
        self._update_progress(0, "Iniciando…")

        self.engine = AudioConverterEngine(self.events)
        self.worker = threading.Thread(
            target=self.engine.run,
            args=(url, self.format_var.get(), self.quality_var.get(), self.output_dir),
            daemon=True,
        )
        self.worker.start()

    def _cancel(self) -> None:
        if self.engine:
            self.engine.cancel_event.set()
            self.cancel_btn.configure(state="disabled")
            self._set_status("Cancelando…", self.MUTED)

    def _open_folder(self) -> None:
        open_in_explorer(self.output_dir, self.last_file)

    def _on_close(self) -> None:
        if self.engine:
            self.engine.cancel_event.set()
        self.destroy()

    # -- actualización de la interfaz (solo desde el hilo principal) --
    def _poll_events(self) -> None:
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "progress":
                    self._update_progress(event[1], event[2])
                elif kind == "status":
                    self._set_status(event[1], self.MUTED)
                elif kind == "done":
                    self._on_done(event[1], event[2])
                elif kind == "error":
                    self._on_error(event[1])
                elif kind == "cancelled":
                    self._on_cancelled()
        except queue.Empty:
            pass
        self.after(100, self._poll_events)

    def _update_progress(self, pct, text: str) -> None:
        if pct is None:
            if self.progress.cget("mode") != "indeterminate":
                self.progress.configure(mode="indeterminate")
                self.progress.start()
            self.percent_label.configure(text="…")
        else:
            if self.progress.cget("mode") != "determinate":
                self.progress.stop()
                self.progress.configure(mode="determinate")
            pct = max(0.0, min(float(pct), 100.0))
            self.progress.set(pct / 100)
            self.percent_label.configure(text=f"{int(pct)} %")
        self._set_status(text, self.MUTED)

    def _set_status(self, text: str, color: str) -> None:
        self.status_label.configure(text=text, text_color=color)

    def _set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        self.convert_btn.configure(state=state, text="Procesando…" if busy else "⬇  Convertir a audio")
        self.paste_btn.configure(state=state)
        self.folder_btn.configure(state=state)
        self.format_selector.configure(state=state)
        self.url_entry.configure(state=state)
        self.cancel_btn.configure(state="normal" if busy else "disabled")
        if busy:
            self.quality_selector.configure(state="disabled")
        else:
            self._on_format_change(self.format_var.get())

    def _on_done(self, path: str | None, title: str) -> None:
        self._set_busy(False)
        self._update_progress(100, "")
        self.last_file = path
        name = os.path.basename(path) if path else title
        self._set_status(f"✅ ¡Listo! Guardado como: {name}", self.SUCCESS)
        self.open_btn.grid(row=5, column=0, padx=24, pady=(6, 18), sticky="ew")

    def _on_error(self, message: str) -> None:
        self._set_busy(False)
        self.progress.stop()
        self.progress.configure(mode="determinate")
        self.progress.set(0)
        self.percent_label.configure(text="0 %")
        self._set_status(f"❌ Error: {message}", self.ERROR)

    def _on_cancelled(self) -> None:
        self._set_busy(False)
        self.progress.stop()
        self.progress.configure(mode="determinate")
        self.progress.set(0)
        self.percent_label.configure(text="0 %")
        self._set_status("Conversión cancelada.", self.MUTED)


# ---------------------------------------------------------------------------
# 6) Punto de entrada
# ---------------------------------------------------------------------------

def main() -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            # Icono propio en la barra de tareas y nitidez en pantallas HiDPI.
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AudioConverter.App")
        except Exception:
            pass
    app = AudioConverterApp()
    app.mainloop()


if __name__ == "__main__":
    main()
