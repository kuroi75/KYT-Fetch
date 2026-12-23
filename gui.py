
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import urlopen

from yt_dlp import YoutubeDL
from yt_dlp.version import __version__ as YTDLP_VERSION

try:
    from PIL import Image, ImageOps, ImageTk
except ImportError:
    Image = ImageOps = ImageTk = None


# =========================================================
# GLOBAL CONSTANTS
# =========================================================

BASE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
FFMPEG_DIR = os.path.join(BASE_DIR, "bin")
ICON_FILE = os.path.join(BASE_DIR, "logo.ico")
APP_DATA_DIR = Path(os.getenv("APPDATA", str(Path.home()))) / "KYT Fetch"
SETTINGS_FILE = APP_DATA_DIR / "settings.json"
LEGACY_SETTINGS_FILE = Path(os.getenv("APPDATA", str(Path.home()))) / "KuroiYFetch" / "settings.json"
SONGS_FILE = SETTINGS_FILE.parent / "songs.txt"
LEGACY_SONGS_FILE = LEGACY_SETTINGS_FILE.parent / "songs.txt"
PLACEHOLDER = "Search YouTube or paste a link..."
QUALITY_FORMATS = {
    "Best available": "bestvideo+bestaudio/best",
    "Up to 1080p": "bestvideo[height<=1080]+bestaudio/best[height<=1080]",
    "Up to 720p": "bestvideo[height<=720]+bestaudio/best[height<=720]",
    "Up to 480p": "bestvideo[height<=480]+bestaudio/best[height<=480]",
}

# =========================================================
# GLOBAL VARIABLES
# =========================================================

results = []
selected_url = None
selected_title = None
selected_is_playlist = False
queue = []
is_downloading = False
thumbnail_image = None
accent_buttons = []
preview_request_id = 0
preview_player = None
hover_request_id = 0
stop_queue_event = threading.Event()
last_progress_update = 0.0


# =========================================================
# SETTINGS
# =========================================================

def load_settings():
    # Read settings from the old app folder once so renaming keeps preferences.
    for path in (SETTINGS_FILE, LEGACY_SETTINGS_FILE):
        try:
            with path.open(encoding="utf-8") as file:
                return json.load(file)
        except (OSError, json.JSONDecodeError):
            continue
    return {}


def save_settings():
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        settings.update({"theme": theme_var.get(), "folder": folder_var.get(), "format": format_var.get(), "auto_update_ytdlp": auto_update_var.get()})
        with SETTINGS_FILE.open("w", encoding="utf-8") as file:
            json.dump(settings, file, indent=2)
    except OSError:
        pass


def center_popup(popup):
    """Place a dialog in the center of the current display after sizing it."""
    popup.update_idletasks()
    width = popup.winfo_width()
    height = popup.winfo_height()
    x = max(0, (popup.winfo_screenwidth() - width) // 2)
    y = max(0, (popup.winfo_screenheight() - height) // 2)
    popup.geometry(f"{width}x{height}+{x}+{y}")


# =========================================================
# WINDOW
# =========================================================

settings = load_settings()
window = tk.Tk()
window.title("KYT Fetch — YouTube Downloader")
window.geometry("1180x820")
window.minsize(980, 700)
window.columnconfigure(0, weight=1)
window.rowconfigure(3, weight=1)
try:
    # Put logo.ico beside gui.py (and include it in PyInstaller).
    window.iconbitmap(ICON_FILE)
except tk.TclError:
    pass

# =========================================================
# VARIABLES
# =========================================================

folder_var = tk.StringVar(value=settings.get("folder", str(Path.home() / "Downloads")))
# New users start with video; returning users keep the last chosen format.
format_var = tk.StringVar(value=settings.get("format", "Video (MP4)"))
quality_var = tk.StringVar(value="Best available")
playlist_var = tk.BooleanVar(value=False)
theme_var = tk.StringVar(value=settings.get("theme", "light"))
auto_update_var = tk.BooleanVar(value=settings.get("auto_update_ytdlp", True))
format_var.trace_add("write", lambda *_: save_settings())


# =========================================================
# HELPER FUNCTIONS
# =========================================================

def is_youtube_url(text):
    text = text.lower().strip()
    return text.startswith(("http://", "https://")) and ("youtube.com" in text or "youtu.be" in text)


def youtube_video_id(url):
    """Read common YouTube video links without waiting for yt-dlp."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    parts = parsed.path.strip("/").split("/")
    if host == "youtu.be":
        video_id = parts[0]
    elif host == "youtube.com" or host.endswith(".youtube.com"):
        video_id = (parse_qs(parsed.query).get("v") or [None])[0]
        if not video_id and len(parts) > 1 and parts[0] in ("shorts", "live", "embed"):
            video_id = parts[1]
    else:
        return None
    return video_id if video_id and len(video_id) == 11 and all(c.isalnum() or c in "-_" for c in video_id) else None


def get_video_format():
    return QUALITY_FORMATS[quality_var.get()]


def ydl_options(progress_hook=None, logger=None):
    folder = Path(folder_var.get()).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    options = {
        "outtmpl": str(folder / "%(title)s.%(ext)s"),
        "restrictfilenames": True,
        # Playlist links from the search bar enable this before download.
        "noplaylist": not playlist_var.get(),
        "progress_hooks": [progress_hook] if progress_hook else [],
        # Fetch several fragments at once for DASH/HLS streams when available.
        "concurrent_fragment_downloads": 4,
    }
    if logger is not None:
        options["logger"] = logger
    # Only direct yt-dlp to the bundled FFmpeg directory when it really exists.
    bundled_ffmpeg = os.path.join(FFMPEG_DIR, "ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    has_ffmpeg = os.path.isfile(bundled_ffmpeg) or bool(shutil.which("ffmpeg"))
    if os.path.isdir(FFMPEG_DIR) and os.path.isfile(bundled_ffmpeg):
        options["ffmpeg_location"] = FFMPEG_DIR
    if format_var.get() in ("Audio (MP3)", "Audio (WAV)"):
        codec = "mp3" if format_var.get() == "Audio (MP3)" else "wav"
        audio_processors = [{"key": "FFmpegExtractAudio", "preferredcodec": codec}]
        if codec == "mp3":
            audio_processors[0]["preferredquality"] = "192"
        # YouTube metadata can provide title/artist/album; yt-dlp embeds those
        # tags. MP3 supports embedded cover art; WAV keeps the thumbnail beside it.
        audio_processors.append({"key": "FFmpegMetadata", "add_metadata": True})
        if codec == "mp3":
            audio_processors.append({"key": "EmbedThumbnail"})
        options.update({
            "format": "bestaudio/best",
            "writethumbnail": True,
            "postprocessors": audio_processors,
        })
    else:
        if has_ffmpeg:
            options.update({"format": get_video_format(), "merge_output_format": "mp4"})
        else:
            # Without FFmpeg, select a progressive MP4 that already contains
            # audio and video so yt-dlp does not need to merge separate streams.
            height = {"Best available": "", "Up to 1080p": "[height<=1080]", "Up to 720p": "[height<=720]", "Up to 480p": "[height<=480]"}[quality_var.get()]
            options["format"] = f"best[ext=mp4]{height}/best{height}/best"
    return options


def set_status(text):
    status_var.set(text)


@lru_cache(maxsize=128)
def fetch_thumbnail(url):
    """Reuse downloaded thumbnail bytes when revisiting a result."""
    with urlopen(url, timeout=12) as response:
        return response.read()


def show_thumbnail(url, title="", request_id=None, video_id=None):
    """Load an optional preview without freezing Tk's event loop."""
    global thumbnail_image, preview_request_id
    if request_id is None:
        preview_request_id += 1
        request_id = preview_request_id
    elif request_id != preview_request_id:
        # A newer result was selected while metadata was loading.
        return
    preview_title.config(text=title or "No preview selected")
    thumbnail_label.config(image="", text="Loading thumbnail…")
    if not url and not video_id:
        thumbnail_label.config(text="Thumbnail unavailable")
        return
    if Image is None:
        thumbnail_label.config(text="Install Pillow to show thumbnails")
        return

    def worker():
        try:
            # Some YouTube thumbnails return 404 or expire. Try standard sizes too.
            candidates = [url] if url else []
            if video_id:
                candidates.extend(f"https://i.ytimg.com/vi/{video_id}/{size}.jpg" for size in ("hqdefault", "mqdefault", "default"))
            for candidate in dict.fromkeys(candidates):
                try:
                    image = Image.open(BytesIO(fetch_thumbnail(candidate)))
                    image.load()
                    break
                except Exception:
                    continue
            else:
                raise ValueError("No available thumbnail")
            # Fit to a 16:9 preview card: no stretched, tiny, or ultra-wide art.
            resampling = getattr(Image, "Resampling", Image).LANCZOS
            image = ImageOps.fit(image.convert("RGB"), (320, 180), method=resampling)
            window.after(0, lambda: finish(image, request_id))
        except Exception:
            window.after(0, lambda: thumbnail_label.config(image="", text="Thumbnail unavailable") if request_id == preview_request_id else None)

    def finish(image, completed_request_id):
        global thumbnail_image
        if completed_request_id != preview_request_id:
            return
        thumbnail_image = ImageTk.PhotoImage(image)  # Tk images belong on the UI thread
        thumbnail_label.config(image=thumbnail_image, text="")

    threading.Thread(target=worker, daemon=True).start()


def load_preview(url, fallback_title):
    """Fetch complete metadata, since flat search results may omit thumbnails."""
    global preview_request_id
    preview_request_id += 1
    request_id = preview_request_id
    preview_title.config(text=fallback_title)
    thumbnail_label.config(image="", text="Loading preview…")

    def worker():
        try:
            with YoutubeDL({"quiet": True, "skip_download": True, "noplaylist": True}) as ydl:
                info = ydl.extract_info(url, download=False)
            title = info.get("title", fallback_title)
            image_url = info.get("thumbnail") or ((info.get("thumbnails") or [{}])[-1].get("url"))
            window.after(0, lambda: show_thumbnail(image_url, title, request_id))
        except Exception:
            window.after(0, lambda: show_thumbnail(None, fallback_title, request_id))

    threading.Thread(target=worker, daemon=True).start()


def stop_hover_preview(_event=None):
    """Stop a hover video preview when the pointer leaves its thumbnail."""
    global preview_player, hover_request_id
    hover_request_id += 1  # Invalidate any stream lookup still in progress.
    if preview_player and preview_player.poll() is None:
        preview_player.terminate()
    preview_player = None


def play_hover_preview(url):
    """Use ffplay, when available, to play a muted hover preview in its own window."""
    global preview_player, hover_request_id
    stop_hover_preview()
    request_id = hover_request_id
    ffplay = shutil.which("ffplay") or os.path.join(FFMPEG_DIR, "ffplay.exe")
    if not os.path.exists(ffplay):
        set_status("Hover video preview needs ffplay. Install FFmpeg with ffplay to enable it.")
        return
    def worker():
        try:
            with YoutubeDL({"quiet": True, "format": "best[height<=480]/best"}) as ydl:
                info = ydl.extract_info(url, download=False)
            stream_url = info.get("url")
            if stream_url:
                def launch():
                    global preview_player
                    if request_id != hover_request_id:
                        return
                    preview_player = subprocess.Popen([ffplay, "-autoexit", "-loglevel", "error", "-an", stream_url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    # Surface launch failures instead of silently swallowing them.
                    window.after(1200, lambda: set_status("Live preview is playing in the FFplay window." if preview_player and preview_player.poll() is None else "FFplay could not play this preview. Check that FFmpeg/ffplay is installed and on PATH."))
                window.after(0, launch)
            else:
                window.after(0, lambda: set_status("No playable preview stream was found for this video."))
        except Exception as error:
            window.after(0, lambda message=str(error): set_status(f"Could not start live preview: {message}"))
    threading.Thread(target=worker, daemon=True).start()


def draw_theme_switch(colors, dark):
    """A small light/dark pill switch inspired by the supplied reference."""
    theme_button.delete("all")
    theme_button.config(bg=colors["bg"])
    track = colors["surface"] if dark else "#dbeafe"
    theme_button.create_oval(2, 2, 24, 24, fill=track, outline=track)
    theme_button.create_rectangle(13, 2, 47, 24, fill=track, outline=track)
    theme_button.create_oval(36, 2, 58, 24, fill=track, outline=track)
    x = 47 if dark else 13
    theme_button.create_oval(x - 8, 5, x + 8, 21, fill=colors["accent"], outline="")
    theme_button.create_text(x, 13, text="☾" if dark else "☀", fill="#ffffff", font=("Arial", 9, "bold"))


def apply_theme():
    dark = theme_var.get() == "dark"
    # A small blue accent and soft neutral surfaces keep the interface modern
    # without turning it into a busy collection of colors.
    # Deep ink surfaces and a restrained electric-blue accent keep controls clear
    # while giving the desktop app a cleaner, current visual hierarchy.
    colors = ({"bg": "#0b1120", "surface": "#172238", "input": "#0d1729", "text": "#f1f5f9", "muted": "#a9b8cc", "accent": "#6366f1", "accent_active": "#4f46e5", "select": "#3730a3"}
              if dark else {"bg": "#f1f5f9", "surface": "#ffffff", "input": "#ffffff", "text": "#172033", "muted": "#64748b", "accent": "#4f46e5", "accent_active": "#4338ca", "select": "#c7d2fe"})
    style = ttk.Style(window)
    style.theme_use("clam")
    style.configure("TCombobox", fieldbackground=colors["input"], background=colors["surface"], foreground=colors["text"])
    style.map("TCombobox", fieldbackground=[("readonly", colors["input"])], foreground=[("readonly", colors["text"])])
    style.configure("Horizontal.TProgressbar", background=colors["accent"], troughcolor=colors["input"])
    style.configure("TNotebook", background=colors["bg"], borderwidth=0)
    style.configure("TNotebook.Tab", background=colors["surface"], foreground=colors["muted"], padding=(14, 8), font=("Arial", 9, "bold"))
    style.map("TNotebook.Tab", background=[("selected", colors["accent"])], foreground=[("selected", "#ffffff")])
    style.configure("TCombobox", padding=5)
    style.configure("TLabel", background=colors["bg"], foreground=colors["text"])
    window.config(bg=colors["bg"])

    def paint(parent):
        for widget in parent.winfo_children():
            if isinstance(widget, ttk.Widget):
                paint(widget)
                continue
            if isinstance(widget, (tk.Frame, tk.Toplevel, tk.LabelFrame)):
                widget.config(bg=colors["bg"])
                if isinstance(widget, tk.LabelFrame): widget.config(fg=colors["text"])
            elif isinstance(widget, (tk.Label, tk.Checkbutton)):
                widget.config(bg=colors["bg"], fg=colors["text"], activebackground=colors["bg"], activeforeground=colors["text"])
                if isinstance(widget, tk.Checkbutton):
                    # Tk uses the checkbutton foreground for the tick; give it
                    # a dark-mode surface so the white tick stands out. Light
                    # mode retains the existing pale checkbox square.
                    widget.config(selectcolor=colors["surface"] if dark else "#e2e8f0")
            elif isinstance(widget, tk.Button):
                widget.config(bg=colors["surface"], fg=colors["text"], activebackground=colors["accent"], activeforeground="#ffffff", relief="flat", bd=0, padx=10, pady=6, cursor="hand2")
            elif isinstance(widget, (tk.Entry, tk.Text)):
                # Entry and Text widgets both support a configurable caret.
                widget.config(bg=colors["input"], fg=colors["text"], insertbackground=colors["text"], insertwidth=2, selectbackground=colors["select"], selectforeground="#ffffff", highlightthickness=1, highlightbackground=colors["surface"], highlightcolor=colors["accent"], relief="flat", bd=0)
            elif isinstance(widget, tk.Listbox):
                # Listboxes share the palette but do not have an insertion caret option.
                widget.config(bg=colors["input"], fg=colors["text"], selectbackground=colors["select"], selectforeground="#ffffff", highlightthickness=1, highlightbackground=colors["surface"], highlightcolor=colors["accent"], relief="flat", bd=0)
            paint(widget)
    paint(window)
    draw_theme_switch(colors, dark)
    menu_button.config(bg=colors["surface"], fg=colors["text"], activebackground=colors["accent"], activeforeground="#ffffff")
    app_menu.config(bg=colors["surface"], fg=colors["text"], activebackground=colors["accent"], activeforeground="#ffffff")
    for button in accent_buttons:
        if button.winfo_exists():
            button.config(bg=colors["accent"], fg="#ffffff", activebackground=colors["accent_active"], activeforeground="#ffffff", relief="flat", bd=0, cursor="hand2")


def toggle_theme():
    theme_var.set("light" if theme_var.get() == "dark" else "dark")
    apply_theme()
    save_settings()


def clear_placeholder(_=None):
    if search_entry.get() == PLACEHOLDER:
        search_entry.delete(0, tk.END)
        # The old version always used black here, even in dark mode.
        search_entry.config(fg="#f8fafc" if theme_var.get() == "dark" else "#0f172a")


def restore_placeholder(_=None):
    if not search_entry.get().strip():
        search_entry.insert(0, PLACEHOLDER)
        search_entry.config(fg="gray")


def search():
    global results, selected_url, selected_title, selected_is_playlist
    query = search_entry.get().strip()
    if not query or query == PLACEHOLDER:
        set_status("Enter a search term or a YouTube link.")
        return
    search_button.config(state="disabled")
    result_list.delete(0, tk.END)
    selected_url = selected_title = None
    selected_is_playlist = False
    set_status("Searching…")

    video_id = youtube_video_id(query) if is_youtube_url(query) else None
    if video_id and "list=" not in query.lower():
        # A video ID is enough to select and preview a pasted link immediately.
        # oEmbed supplies the title in the background without a full yt-dlp extraction.
        selected_url = f"https://www.youtube.com/watch?v={video_id}"
        selected_title = "YouTube video"
        current_url = selected_url
        show_thumbnail(None, selected_title, video_id=video_id)
        set_status("Link ready. Download or add it to the queue.")

        def fetch_title():
            global selected_title
            try:
                endpoint = "https://www.youtube.com/oembed?" + urlencode({"url": current_url, "format": "json"})
                with urlopen(endpoint, timeout=4) as response:
                    title = json.load(response).get("title")
                def display_title():
                    global selected_title
                    if selected_url == current_url and title:
                        selected_title = title
                        preview_title.config(text=title)
                window.after(0, display_title)
            except Exception:
                pass  # The link remains usable if title lookup fails.
        threading.Thread(target=fetch_title, daemon=True).start()
        search_button.config(state="normal")
        return

    def worker():
        global results, selected_url, selected_title, selected_is_playlist
        try:
            if is_youtube_url(query):
                is_playlist_link = "list=" in query.lower()
                # Flat playlist extraction reliably returns one selectable row
                # per video without fetching every video's full metadata first.
                link_options = {"quiet": True, "skip_download": True, "noplaylist": False}
                if is_playlist_link:
                    link_options["extract_flat"] = "in_playlist"
                with YoutubeDL(link_options) as ydl:
                    info = ydl.extract_info(query, download=False)
                first_video = next((entry for entry in (info.get("entries") or []) if entry), {})
                is_playlist = (info.get("_type") == "playlist" or bool(info.get("playlist_count"))
                               or "list=" in query.lower())
                title = info.get("title", "Selected link")
                if is_playlist:
                    # Show playlist entries in the individual results list so
                    # users can preview and choose specific videos to download.
                    results = [entry for entry in (info.get("entries") or []) if entry]
                    selected_url = selected_title = None
                    selected_is_playlist = False
                    if not results:
                        window.after(0, lambda: set_status("No accessible videos were found in this playlist. Check the link or playlist permissions."))
                        return
                    window.after(0, render_results)
                    window.after(0, lambda count=len(results), name=title: set_status(f"Playlist: {name} — loaded {count} videos. Select a video to preview or download."))
                    window.after(0, lambda: playlist_var.set(False))
                    return
                selected_url = query
                selected_is_playlist = False
                selected_title = title
                image_url = (info.get("thumbnail") or ((info.get("thumbnails") or [{}])[-1].get("url"))
                             or first_video.get("thumbnail") or ((first_video.get("thumbnails") or [{}])[-1].get("url")))
                ready_text = "Link ready."
                window.after(0, lambda image=image_url, name=selected_title: show_thumbnail(image, name))
                window.after(0, lambda text=ready_text: set_status(text))
                return
            with YoutubeDL({"quiet": True, "extract_flat": True}) as ydl:
                data = ydl.extract_info(f"ytsearch10:{query}", download=False)
            results = data.get("entries", []) if data else []
            window.after(0, render_results)
        except Exception as error:
            window.after(0, lambda message=str(error): set_status(f"Search failed: {message}"))
        finally:
            window.after(0, lambda: search_button.config(state="normal"))
    threading.Thread(target=worker, daemon=True).start()


def render_results():
    result_list.delete(0, tk.END)
    for video in results:
        duration = video.get("duration") or 0
        time_text = f"{int(duration)//60}:{int(duration)%60:02d}" if duration else ""
        result_list.insert(tk.END, f"{video.get('title', 'Unknown')}  |  {video.get('channel') or video.get('uploader', 'Unknown')}  |  {time_text}")
    set_status(f"Found {len(results)} results. Select one to preview and queue.")


def select_result(_=None):
    global selected_url, selected_title, selected_is_playlist
    selection = result_list.curselection()
    if not selection:
        set_status("Select a search result first.")
        return
    video = results[selection[0]]
    video_id = video.get("id")
    if not video_id:
        set_status("This result has no usable video ID.")
        return
    selected_url = f"https://youtube.com/watch?v={video_id}"
    selected_title = video.get("title", "Selected video")
    selected_is_playlist = False
    # Flat search results usually include a thumbnail. Avoid a second yt-dlp
    # extraction just to display it. YouTube's standard thumbnail is a fallback.
    thumbnails = video.get("thumbnails") or []
    image_url = video.get("thumbnail") or next((t.get("url") for t in reversed(thumbnails) if t.get("url")), None)
    show_thumbnail(image_url, selected_title, video_id=video_id)
    set_status(f"Selected: {selected_title}")


def add_selected_to_queue():
    if not selected_url:
        set_status("Select a result or paste a link first.")
        return
    if selected_url in [item[0] for item in queue]:
        set_status("That item is already in the queue.")
        return
    queue.append((selected_url, selected_title or selected_url))
    refresh_queue()
    set_status(f"Added to queue: {selected_title or selected_url}")


def refresh_queue():
    queue_list.delete(0, tk.END)
    for number, (_, title) in enumerate(queue, 1):
        queue_list.insert(tk.END, f"{number}. {title}")
    queue_count.config(text=f"{len(queue)} item{'s' if len(queue) != 1 else ''} queued")


def remove_from_queue():
    chosen = queue_list.curselection()
    if chosen:
        queue.pop(chosen[0])
        refresh_queue()


def clear_queue():
    queue.clear()
    refresh_queue()


def import_queue():
    path = filedialog.askopenfilename(title="Import queue", filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
    if not path:
        return
    try:
        with open(path, encoding="utf-8") as file:
            entries = [line.strip() for line in file if line.strip()]
        queue.extend((entry, entry) for entry in entries if entry not in [url for url, _ in queue])
        refresh_queue()
        set_status(f"Imported {len(entries)} queue items.")
    except OSError as error:
        set_status(f"Could not import queue: {error}")


def open_bulk_dialog():
    """Restore the V4 bulk workflow: paste one song name or URL per line."""
    popup = tk.Toplevel(window)
    popup.title("Bulk Download")
    popup.geometry("900x640")
    popup.minsize(720, 520)
    center_popup(popup)
    popup.transient(window)
    popup.grab_set()
    popup.columnconfigure(0, weight=1)
    popup.rowconfigure(1, weight=1)

    tk.Label(popup, text="📦 Bulk Download", font=("Arial", 18, "bold")).grid(row=0, column=0, pady=(12, 4))
    # Notebook tabs keep the existing text-list bulk tool and playlist-link tool together.
    tabs = ttk.Notebook(popup)
    tabs.grid(row=1, column=0, sticky="nsew", padx=12, pady=6)
    text_tab = tk.Frame(tabs)
    playlist_tab = tk.Frame(tabs)
    tabs.add(text_tab, text="Bulk list")
    tabs.add(playlist_tab, text="Playlist by link")
    text_tab.columnconfigure(0, weight=1)
    text_tab.rowconfigure(0, weight=1)
    text = tk.Text(text_tab, font=("Consolas", 10), wrap="word")
    text.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)
    tk.Label(text_tab, text="Paste one YouTube link or song/video name per line. Names use the first YouTube search result.").grid(row=1, column=0, padx=8)

    # Playlist tab: fetch metadata without downloading, then display a selectable video list.
    playlist_tab.columnconfigure(0, weight=1)
    playlist_tab.rowconfigure(2, weight=1)
    link_row = tk.Frame(playlist_tab)
    link_row.grid(row=0, column=0, sticky="ew", padx=8, pady=8)
    link_row.columnconfigure(0, weight=1)
    playlist_url_var = tk.StringVar()
    playlist_entry = tk.Entry(link_row, textvariable=playlist_url_var)
    playlist_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
    playlist_status = tk.StringVar(value="Paste a playlist URL, then choose Load playlist.")
    playlist_format_var = tk.StringVar(value="Video (MP4)")
    tk.Label(playlist_tab, text="Download as:").grid(row=1, column=0, sticky="w", padx=8)
    ttk.Combobox(playlist_tab, textvariable=playlist_format_var, values=["Video (MP4)", "Audio (MP3)", "Audio (WAV)"], state="readonly", width=18).grid(row=1, column=0, sticky="e", padx=8)
    playlist_status_label = tk.Label(playlist_tab, textvariable=playlist_status, anchor="w")
    playlist_status_label.grid(row=1, column=1, sticky="ew", padx=8)
    playlist_list = tk.Listbox(playlist_tab, selectmode=tk.EXTENDED, height=12, font=("Arial", 10), activestyle="none")
    playlist_list.grid(row=2, column=0, sticky="nsew", padx=(8, 5), pady=8)
    playlist_preview = tk.Label(playlist_tab, text="Select a video to preview", anchor="center", width=34, height=10, wraplength=300)
    playlist_preview.grid(row=2, column=1, sticky="nsew", padx=(5, 8), pady=8)
    playlist_tab.columnconfigure(0, weight=3)
    playlist_tab.columnconfigure(1, weight=2)
    playlist_items = []
    playlist_photos = {}  # Keep Tk image references alive while the list is open.

    def entries():
        return [line.strip() for line in text.get("1.0", tk.END).splitlines() if line.strip()]

    def load_saved():
        try:
            text.delete("1.0", tk.END)
            source_file = SONGS_FILE if SONGS_FILE.exists() else LEGACY_SONGS_FILE
            text.insert("1.0", source_file.read_text(encoding="utf-8"))
        except OSError:
            set_status("No saved songs.txt list found yet.")

    def save_list():
        values = entries()
        if not values:
            set_status("There is nothing to save.")
            return
        try:
            SONGS_FILE.parent.mkdir(parents=True, exist_ok=True)
            SONGS_FILE.write_text("\n".join(values) + "\n", encoding="utf-8")
            set_status("Saved your bulk list to songs.txt.")
        except OSError as error:
            set_status(f"Could not save songs.txt: {error}")

    def add_bulk(start=False):
        values = entries()
        if not values:
            set_status("Enter at least one item for bulk download.")
            return
        audio_mode = messagebox.askyesno(
            "Bulk download format",
            "Download these items as audio (MP3)?\n\nChoose No to download video (MP4).",
            parent=popup,
        )
        if audio_mode:
            audio_choice = messagebox.askyesno("Audio type", "Save audio as WAV?\n\nChoose No for MP3.", parent=popup)
            format_var.set("Audio (WAV)" if audio_choice else "Audio (MP3)")
        else:
            format_var.set("Video (MP4)")
        known = [url for url, _ in queue]
        for value in values:
            # URLs are passed through. For audio searches, prefix the query
            # with "audio " so yt-dlp searches for an audio-oriented result.
            query = f"audio {value}" if audio_mode else value
            source = value if is_youtube_url(value) else f"ytsearch1:{query}"
            if source not in known:
                queue.append((source, value))
                known.append(source)
        refresh_queue()
        popup.destroy()
        set_status(f"Added {len(values)} bulk items to the queue.")
        if start:
            start_queue()

    def load_playlist():
        url = playlist_url_var.get().strip()
        if not is_youtube_url(url) or "list=" not in url.lower():
            messagebox.showerror("Playlist link required", "Paste a YouTube playlist URL containing a playlist ID.", parent=popup)
            return
        playlist_status.set("Loading playlist videos…")
        playlist_list.delete(0, tk.END)
        playlist_items.clear()
        def worker():
            try:
                with YoutubeDL({"quiet": True, "extract_flat": True, "skip_download": True}) as ydl:
                    info = ydl.extract_info(url, download=False)
                entries = [item for item in (info.get("entries") or []) if item]
                def show_entries():
                    playlist_items.extend(entries)
                    for i, item in enumerate(entries, 1):
                        playlist_list.insert(tk.END, f"{i}. {item.get('title', 'Untitled video')}")
                    playlist_status.set(f"Loaded {len(entries)} videos. Select one to preview; select multiple for selective download.")
                window.after(0, show_entries)
            except Exception as error:
                window.after(0, lambda message=str(error): playlist_status.set(f"Could not load playlist: {message}"))
        threading.Thread(target=worker, daemon=True).start()

    def preview_playlist_item(_=None):
        chosen = playlist_list.curselection()
        if not chosen:
            return
        item = playlist_items[chosen[0]]
        thumb = item.get("thumbnails", [{}])[-1].get("url") if item.get("thumbnails") else item.get("thumbnail")
        playlist_preview.config(text=item.get("title", ""), image="")
        if not thumb or Image is None:
            return
        def worker():
            try:
                image = Image.open(BytesIO(fetch_thumbnail(thumb))).convert("RGB")
                image = ImageOps.fit(image, (320, 180), method=getattr(Image, "Resampling", Image).LANCZOS)
                def display():
                    if not popup.winfo_exists() or playlist_list.curselection() != chosen:
                        return
                    photo = ImageTk.PhotoImage(image)
                    playlist_photos[chosen[0]] = photo
                    playlist_preview.config(image=photo, text=item.get("title", ""))
                window.after(0, display)
            except Exception:
                pass
        threading.Thread(target=worker, daemon=True).start()

    def download_playlist_selection(all_items=False):
        selected = list(range(len(playlist_items))) if all_items else list(playlist_list.curselection())
        if not selected:
            messagebox.showinfo("Select videos", "Load a playlist and select one or more videos first.", parent=popup)
            return
        playlist_var.set(False)  # Each queued item is a single video from the playlist.
        items = []
        for index in selected:
            item = playlist_items[index]
            video_id = item.get("id")
            if video_id:
                items.append((f"https://www.youtube.com/watch?v={video_id}", item.get("title", "Playlist video")))
        if not items:
            return
        format_var.set(playlist_format_var.get())
        popup.destroy()
        start_download(items)

    tk.Button(link_row, text="Load playlist", command=load_playlist).grid(row=0, column=1)
    playlist_list.bind("<<ListboxSelect>>", preview_playlist_item)
    playlist_preview.bind("<Enter>", lambda _event: play_hover_preview(f"https://www.youtube.com/watch?v={playlist_items[playlist_list.curselection()[0]].get('id')}" ) if playlist_list.curselection() and playlist_items[playlist_list.curselection()[0]].get("id") else None)
    playlist_preview.bind("<Leave>", stop_hover_preview)

    buttons = tk.Frame(popup)
    buttons.grid(row=2, column=0, pady=10)
    tk.Button(buttons, text="Load songs.txt", command=load_saved).pack(side="left", padx=3)
    tk.Button(buttons, text="Save songs.txt", command=save_list).pack(side="left", padx=3)
    tk.Button(buttons, text="Add to queue", command=add_bulk).pack(side="left", padx=3)
    tk.Button(buttons, text="▶ Start bulk download", font=("Arial", 10, "bold"), command=lambda: add_bulk(True)).pack(side="left", padx=3)
    tk.Button(buttons, text="⬇ Download all", command=lambda: download_playlist_selection(True)).pack(side="left", padx=3)
    tk.Button(buttons, text="⬇ Download selected", command=lambda: download_playlist_selection(False)).pack(side="left", padx=3)
    tk.Button(buttons, text="Cancel", command=popup.destroy).pack(side="left", padx=3)
    apply_theme()


def open_playlist_bulk_dialog():
    """Download all videos from one pasted playlist link in one action."""
    popup = tk.Toplevel(window)
    popup.title("Bulk / Playlist Download")
    popup.geometry("680x270")
    popup.resizable(False, False)
    center_popup(popup)
    popup.transient(window)
    popup.grab_set()

    tk.Label(popup, text="📚 Bulk / Playlist Download", font=("Arial", 17, "bold")).pack(pady=(18, 8))
    tk.Label(popup, text="Paste a YouTube playlist link to download every video.").pack(pady=(0, 8))
    url_var = tk.StringVar()
    url_entry = tk.Entry(popup, textvariable=url_var, font=("Arial", 11), width=58)
    url_entry.pack(padx=18, fill="x")
    url_entry.focus_set()

    mode_var = tk.StringVar(value="video")
    choices = tk.Frame(popup)
    choices.pack(pady=10)
    tk.Radiobutton(choices, text="Video (MP4)", variable=mode_var, value="video").pack(side="left", padx=10)
    tk.Radiobutton(choices, text="Audio (MP3)", variable=mode_var, value="mp3").pack(side="left", padx=10)
    tk.Radiobutton(choices, text="Audio (WAV)", variable=mode_var, value="wav").pack(side="left", padx=10)

    def download_playlist():
        url = url_var.get().strip()
        if not is_youtube_url(url) or "list=" not in url.lower():
            messagebox.showerror("Playlist link required", "Paste a YouTube playlist URL containing a playlist ID.", parent=popup)
            return
        format_var.set({"mp3": "Audio (MP3)", "wav": "Audio (WAV)"}.get(mode_var.get(), "Video (MP4)"))
        playlist_var.set(True)
        popup.destroy()
        start_download([(url, "Playlist: " + url)])

    tk.Button(popup, text="▶ DOWNLOAD PLAYLIST", font=("Arial", 10, "bold"), command=download_playlist).pack(pady=(2, 12))
    url_entry.bind("<Return>", lambda _: download_playlist())
    apply_theme()


def choose_folder():
    folder = filedialog.askdirectory(initialdir=folder_var.get())
    if folder:
        folder_var.set(folder)
        save_settings()


def open_settings():
    dialog = tk.Toplevel(window)
    dialog.title("Settings")
    dialog.geometry("380x210")
    dialog.resizable(False, False)
    center_popup(dialog)
    dialog.transient(window)
    dialog.grab_set()
    tk.Label(dialog, text="Settings", font=("Arial", 16, "bold")).pack(pady=(18, 10))
    tk.Checkbutton(dialog, text="Automatically update yt-dlp on app launch", variable=auto_update_var).pack(anchor="w", padx=28)
    tk.Label(dialog, text="Auto-update works for Python/source installs.\nPyInstaller builds need to be rebuilt after an update.", justify="left", wraplength=320).pack(anchor="w", padx=28, pady=10)
    tk.Button(dialog, text="Save settings", command=lambda: (save_settings(), dialog.destroy())).pack(pady=8)
    apply_theme()


def open_update_dialog():
    global update_now_button
    dialog = tk.Toplevel(window)
    dialog.title("Check for yt-dlp update")
    dialog.geometry("400x205")
    dialog.resizable(False, False)
    center_popup(dialog)
    dialog.transient(window)
    dialog.grab_set()
    tk.Label(dialog, text="Check for yt-dlp update", font=("Arial", 15, "bold")).pack(pady=(18, 8))
    tk.Label(dialog, text=f"Installed version: {YTDLP_VERSION}").pack()
    tk.Label(dialog, text="Choose Update now to ask pip for the newest version.", wraplength=330).pack(pady=12)
    update_now_button = tk.Button(dialog, text="↻ UPDATE NOW", font=("Arial", 10, "bold"), command=update_ytdlp)
    update_now_button.pack()
    apply_theme()


def restore_update_button():
    if "update_now_button" in globals() and update_now_button.winfo_exists():
        update_now_button.config(state="normal", text="↻ UPDATE NOW")


def update_ytdlp(silent=False):
    """Update yt-dlp for source installs; bundled EXEs must be rebuilt."""
    if getattr(sys, "frozen", False):
        messagebox.showinfo(
            "yt-dlp update",
            "This is a PyInstaller build, so yt-dlp is inside the EXE.\n\n"
            "Update yt-dlp in your development environment, then rebuild the EXE."
        )
        return
    if not silent and not messagebox.askyesno(
        "Update yt-dlp",
        f"Installed version: {YTDLP_VERSION}\n\nDownload and install the newest yt-dlp now?"
    ):
        return
    if "update_now_button" in globals() and update_now_button.winfo_exists():
        update_now_button.config(state="disabled", text="Updating yt-dlp…")

    def worker():
        try:
            result = subprocess.run(
                [sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp"],
                capture_output=True, text=True, check=False
            )
            if result.returncode:
                raise RuntimeError(result.stderr.strip() or "pip could not complete the update")
            if silent:
                window.after(0, lambda: set_status("yt-dlp was checked and updated if a newer version was available. Restart to use an update."))
            else:
                window.after(0, lambda: messagebox.showinfo("yt-dlp updated", "yt-dlp was updated. Restart KYT Fetch to use the new version."))
        except Exception as error:
            window.after(0, lambda message=str(error): messagebox.showerror("yt-dlp update failed", message))
        finally:
            window.after(0, restore_update_button)

    threading.Thread(target=worker, daemon=True).start()


def run_auto_update():
    """Check once on startup when the user has enabled source updates."""
    if auto_update_var.get() and not getattr(sys, "frozen", False):
        update_ytdlp(silent=True)


def progress_hook(data):
    global last_progress_update
    if data.get("status") == "downloading":
        now = time.monotonic()
        if now - last_progress_update < 0.15:
            return  # Avoid flooding the UI with progress callbacks.
        last_progress_update = now
        total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
        amount = data.get("downloaded_bytes", 0)
        percent = amount / total * 100 if total else 0
        text = f"{data.get('_percent_str', '0%').strip()}  |  {data.get('_speed_str', '?')}  |  ETA {data.get('_eta_str', '?')}"
        window.after(0, lambda: (progress_bar.config(value=percent), progress_label.config(text=text)))
    elif data.get("status") == "finished":
        window.after(0, lambda: (progress_bar.config(value=100), progress_label.config(text="Processing file…")))


def set_controls(enabled):
    state = "normal" if enabled else "disabled"
    for control in (search_button, select_button, queue_button, download_button, start_queue_button):
        control.config(state=state)


def start_download(items):
    global is_downloading
    if is_downloading:
        return
    if not items:
        set_status("Your queue is empty.")
        return
    try:
        Path(folder_var.get()).expanduser().mkdir(parents=True, exist_ok=True)
    except OSError as error:
        set_status(f"The save folder cannot be used: {error}")
        return
    if playlist_var.get() and len(items) > 1:
        if not messagebox.askyesno("Playlist option", "Playlist mode is enabled. Each queued playlist link may download many videos. Continue?"):
            return
    # Read Tk variables on the UI thread once. Workers use this snapshot.
    try:
        download_options = ydl_options(progress_hook)
    except OSError as error:
        set_status(f"The save folder cannot be used: {error}")
        return
    stop_queue_event.clear()
    stop_queue_button.config(state="normal")
    is_downloading = True
    set_controls(False)
    progress_bar.config(value=0)

    def worker():
        failed = []
        failure_details = []
        attempted = 0
        for number, (url, title) in enumerate(items, 1):
            if stop_queue_event.is_set():
                break
            attempted += 1
            window.after(0, lambda n=number, total=len(items), name=title: set_status(f"Downloading {n}/{total}: {name}"))
            class DownloadLogger:
                def debug(self, message):
                    pass
                def warning(self, message):
                    pass
                def error(self, message):
                    failure_details.append(str(message))
            try:
                with YoutubeDL({**download_options, "logger": DownloadLogger()}) as ydl:
                    # yt-dlp returns a non-zero code for failures without always raising an exception.
                    result_code = ydl.download([url])
                if result_code:
                    failed.append(title)
                    failure_details.append(f"{title}: yt-dlp returned code {result_code}")
            except Exception as error:
                failed.append(title)
                failure_details.append(f"{title}: {error}")
                window.after(0, lambda name=title, err=error: set_status(f"Skipped {name}: {err}"))
        detail = failure_details[-1] if failure_details else ""
        window.after(0, lambda: finish_download(attempted, failed, detail, len(items)))
    threading.Thread(target=worker, daemon=True).start()


def download_selected():
    if selected_url:
        if selected_is_playlist and not messagebox.askyesno(
            "Download playlist",
            "This link is a playlist. Download every video in it?",
            parent=window,
        ):
            return
        # Keep playlist extraction enabled for the selected playlist URL.
        if selected_is_playlist:
            playlist_var.set(True)
        start_download([(selected_url, selected_title or selected_url)])
    else:
        set_status("Select a result or paste a YouTube link first.")


def start_queue():
    start_download(list(queue))


def stop_queue():
    stop_queue_event.set()
    stop_queue_button.config(state="disabled")
    set_status("Stopping after the current download…")


def finish_download(total, failed, detail="", planned=None):
    global is_downloading
    is_downloading = False
    set_controls(True)
    stop_queue_button.config(state="disabled")
    succeeded = total - len(failed)
    if planned is not None and total < planned:
        progress_label.config(text="Queue stopped")
        set_status(f"Stopped after {total} of {planned} items. {succeeded} completed, {len(failed)} failed.")
    elif failed:
        progress_label.config(text="Finished with some errors")
        summary = f"Completed {succeeded} of {total} downloads. {len(failed)} failed."
        set_status(f"{summary} {detail}" if detail else f"{summary} Check the links and try again.")
    else:
        progress_label.config(text="All downloads completed ✓")
        set_status(f"Completed successfully — {succeeded} of {total} downloads finished.")


# =========================================================
# USER INTERFACE
# =========================================================

# ---------------------------------------------------------
# APP HEADER, THEME SWITCH, AND THREE-DOT MENU
# ---------------------------------------------------------

header = tk.Frame(window)
header.grid(row=0, column=0, sticky="ew", padx=24, pady=(18, 8))
header.columnconfigure(0, weight=1)
tk.Label(header, text="🎵 KYT Fetch", font=("Arial", 24, "bold")).grid(row=0, column=0, sticky="w")
theme_button = tk.Canvas(header, width=60, height=28, highlightthickness=0, cursor="hand2")
theme_button.grid(row=0, column=1, sticky="e", padx=(0, 10))
theme_button.bind("<Button-1>", lambda _: toggle_theme())
menu_button = tk.Menubutton(header, text="⋮", font=("Arial", 18, "bold"), width=2, cursor="hand2", relief="flat")
menu_button.grid(row=0, column=2, sticky="e")
app_menu = tk.Menu(menu_button, tearoff=False)
app_menu.add_command(label="Settings", command=open_settings)
app_menu.add_command(label="Check update", command=open_update_dialog)
menu_button.config(menu=app_menu)
tk.Label(header, text="Search, preview, queue, and download", font=("Arial", 10)).grid(row=1, column=0, sticky="w")
mode_actions = tk.Frame(window)
mode_actions.grid(row=1, column=0, pady=(0, 8))
tk.Button(mode_actions, text="👤 INDIVIDUAL DOWNLOAD", font=("Arial", 10, "bold"), command=lambda: search_entry.focus_set()).pack(side="left", padx=5, ipady=7, ipadx=8)
tk.Button(mode_actions, text="📦 BULK DOWNLOAD", font=("Arial", 10, "bold"), command=open_bulk_dialog).pack(side="left", padx=5, ipady=7, ipadx=8)

# ---------------------------------------------------------
# SEARCH BAR
# ---------------------------------------------------------

search_frame = tk.Frame(window)
search_frame.grid(row=2, column=0, sticky="ew", padx=24, pady=(0, 8))
search_frame.columnconfigure(0, weight=1)
search_entry = tk.Entry(search_frame, font=("Arial", 15), fg="gray")
search_entry.grid(row=0, column=0, sticky="ew", ipady=11, padx=(0, 8))
search_entry.insert(0, PLACEHOLDER)
search_entry.bind("<FocusIn>", clear_placeholder)
search_entry.bind("<FocusOut>", restore_placeholder)
search_entry.bind("<Return>", lambda _: search())
search_button = tk.Button(search_frame, text="🔎 SEARCH", font=("Arial", 10, "bold"), command=search)
search_button.grid(row=0, column=1, padx=(10, 0), ipady=7)
accent_buttons.append(search_button)

# ---------------------------------------------------------
# MAIN CONTENT: SEARCH RESULTS AND PREVIEW PANEL
# ---------------------------------------------------------

content = tk.Frame(window)
content.grid(row=3, column=0, sticky="nsew", padx=24)
content.columnconfigure(0, weight=3)
content.columnconfigure(1, weight=2)
content.rowconfigure(1, weight=1)
tk.Label(content, text="Search results", font=("Arial", 13, "bold")).grid(row=0, column=0, sticky="w")
result_list = tk.Listbox(content, font=("Arial", 11), selectmode=tk.SINGLE, activestyle="none", highlightthickness=1)
result_list.grid(row=1, column=0, sticky="nsew", padx=(0, 14), pady=(4, 0))
result_list.bind("<Double-Button-1>", select_result)
result_list.bind("<<ListboxSelect>>", select_result)

# ---------------------------------------------------------
# PREVIEW AND DOWNLOAD QUEUE PANEL
# ---------------------------------------------------------

side = tk.Frame(content)
side.grid(row=0, column=1, rowspan=2, sticky="nsew")
tk.Label(side, text="Preview", font=("Arial", 13, "bold")).pack(anchor="w")
# Keep a real 16:9 card for the image.  Previously the queue below it could
# squeeze the label down to a thin horizontal strip.
preview_card = tk.Frame(side, width=320, height=180, relief="flat", bd=0)
preview_card.pack(fill="x", pady=(6, 8))
preview_card.pack_propagate(False)
thumbnail_label = tk.Label(preview_card, text="Select a result to preview", anchor="center", font=("Arial", 10))
thumbnail_label.pack(fill="both", expand=True)
thumbnail_label.bind("<Enter>", lambda _event: play_hover_preview(selected_url) if selected_url and not selected_is_playlist else None)
thumbnail_label.bind("<Leave>", stop_hover_preview)
preview_title = tk.Label(side, text="No preview selected", justify="left", wraplength=320)
preview_title.pack(anchor="w")
select_button = tk.Button(side, text="✓ SELECT / PREVIEW", command=select_result)
select_button.pack(fill="x", pady=(4, 2))
queue_button = tk.Button(side, text="＋ ADD TO QUEUE", font=("Arial", 10, "bold"), command=add_selected_to_queue)
queue_button.pack(fill="x", pady=(2, 4))
accent_buttons.append(queue_button)
tk.Label(side, text="Download queue", font=("Arial", 13, "bold")).pack(anchor="w", pady=(6, 0))
# Four rows keep the queue useful while leaving room for the full preview.
queue_list = tk.Listbox(side, height=3)
queue_list.pack(fill="x", pady=(4, 2))
queue_count = tk.Label(side, text="0 items queued")
queue_count.pack(anchor="w")
queue_actions = tk.Frame(side)
queue_actions.pack(fill="x", pady=(3, 0))
tk.Button(queue_actions, text="Remove", command=remove_from_queue).pack(side="left")
tk.Button(queue_actions, text="Clear", command=clear_queue).pack(side="left", padx=4)
tk.Button(queue_actions, text="Import .txt", command=import_queue).pack(side="left")
bulk_actions = tk.Frame(side)
bulk_actions.pack(fill="x", pady=(7, 0))
tk.Button(bulk_actions, text="📦 BULK DOWNLOAD", font=("Arial", 10, "bold"), command=open_bulk_dialog).pack(fill="x")
tk.Button(bulk_actions, text="📚 BULK / PLAYLIST", font=("Arial", 10, "bold"), command=open_playlist_bulk_dialog).pack(fill="x", pady=(4, 0))

# ---------------------------------------------------------
# DOWNLOAD OPTIONS
# ---------------------------------------------------------

options = tk.LabelFrame(window, text="Download options", font=("Arial", 11, "bold"))
options.grid(row=4, column=0, sticky="ew", padx=24, pady=10)
options.columnconfigure(4, weight=1)
tk.Label(options, text="Format:").grid(row=0, column=0, padx=(10, 4), pady=8)
ttk.Combobox(options, textvariable=format_var, values=["Video (MP4)", "Audio (MP3)", "Audio (WAV)"], state="readonly", width=14).grid(row=0, column=1, pady=8)
tk.Label(options, text="Quality:").grid(row=0, column=2, padx=(16, 4))
ttk.Combobox(options, textvariable=quality_var, values=list(QUALITY_FORMATS), state="readonly", width=16).grid(row=0, column=3)
tk.Checkbutton(options, text="Download entire playlist", variable=playlist_var).grid(row=0, column=4, padx=16)
tk.Label(options, text="Save folder:").grid(row=1, column=0, padx=(10, 4), pady=(0, 9))
tk.Entry(options, textvariable=folder_var).grid(row=1, column=1, columnspan=3, sticky="ew", pady=(0, 9))
tk.Button(options, text="Browse", command=choose_folder).grid(row=1, column=4, padx=(8, 10), pady=(0, 9))

# ---------------------------------------------------------
# DOWNLOAD ACTIONS, PROGRESS, AND STATUS
# ---------------------------------------------------------

actions = tk.Frame(window)
actions.grid(row=5, column=0, pady=(0, 4))
download_button = tk.Button(actions, text="⬇ DOWNLOAD SELECTED", font=("Arial", 11, "bold"), command=download_selected)
download_button.pack(side="left", padx=4, ipady=6)
start_queue_button = tk.Button(actions, text="▶ START QUEUE", font=("Arial", 11, "bold"), command=start_queue)
start_queue_button.pack(side="left", padx=4, ipady=6)
stop_queue_button = tk.Button(actions, text="Stop after current", command=stop_queue, state="disabled")
stop_queue_button.pack(side="left", padx=4)
accent_buttons.extend((download_button, start_queue_button))
progress_bar = ttk.Progressbar(window, orient="horizontal", mode="determinate", maximum=100)
progress_bar.grid(row=6, column=0, sticky="ew", padx=24, pady=(4, 2))
progress_label = tk.Label(window, text="")
progress_label.grid(row=7, column=0)
status_var = tk.StringVar(value="Ready. Search for a video or paste a link.")
tk.Label(window, textvariable=status_var, anchor="w").grid(row=8, column=0, sticky="ew", padx=24, pady=(3, 12))

window.bind("<Control-f>", lambda _: search_entry.focus_set())
window.protocol("WM_DELETE_WINDOW", lambda: (save_settings(), window.destroy()))
apply_theme()
window.after(1000, run_auto_update)
window.mainloop()
