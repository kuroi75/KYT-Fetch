import os
import sys
from yt_dlp import YoutubeDL


if getattr(sys, 'frozen', False):
    BASE_DIR = sys._MEIPASS
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

FFMPEG_DIR = os.path.join(BASE_DIR, "bin")


def download_video(url, save_path, mode, progress_callback=None):
    if mode == "audio":
        ydl_opts = {
            "format": "bestaudio/best",
            "outtmpl": f"{save_path}/%(title)s.%(ext)s",
            "noplaylist": True,
            "ffmpeg_location": FFMPEG_DIR,
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
        }
    else:
        ydl_opts = {
            "format": "bestvideo+bestaudio/best",
            "outtmpl": f"{save_path}/%(title)s.%(ext)s",
            "merge_output_format": "mp4",
            "noplaylist": True,
            "ffmpeg_location": FFMPEG_DIR,
        }

    if progress_callback:
        ydl_opts["progress_hooks"] = [progress_callback]

    with YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])