# KYT Fetch

KYT Fetch is a Python/Tkinter desktop app for searching YouTube, previewing videos, building download queues, and saving media as MP4 video or MP3 audio. It uses `yt-dlp`; FFmpeg is used for stream merging and audio conversion when available.

## Features

- Search YouTube by name and show up to 10 results with title, channel, and duration.
- Paste a YouTube video URL or playlist URL into the main search field. Playlist links populate the results list with their videos; select a row to preview or download that video.
- Load a playlist by link in the Bulk Download dialog, preview selected entries, and download all or selected videos.
- Preview thumbnails in a fixed 16:9 area. Hover playback uses `ffplay` in a separate muted window when FFmpeg's `ffplay` is installed.
- Download audio as MP3 at 192 kbps or video as MP4, with best available, 1080p, 720p, and 480p quality options.
- New users default to video. The app remembers the last selected audio/video format.
- When FFmpeg is unavailable, video downloads use a progressive format that does not need stream merging.
- Queue videos, remove or clear items, import a URL list from a text file, or download queued items sequentially.
- Bulk-download names or URLs from a multiline list. Choose audio or video; audio searches add `audio ` to the search query. Load/save the list as `songs.txt`.
- Choose a save folder; theme, folder, format, and yt-dlp auto-update preference are saved in the user's KYT Fetch settings directory.
- Light and dark themes, background network/download work, progress, speed, ETA, and completion/failure status.
- Optional Pillow support displays thumbnails. Without Pillow, downloading and other app features remain available.

## Requirements

- Python 3.10 or newer
- Dependencies in `requirements.txt` (`yt-dlp[default]`)
- FFmpeg recommended for best-quality video merging and required for MP3 extraction. `ffplay` is needed for hover playback.

## Run from source

```powershell
python -m pip install -r requirements.txt
python gui.py
```

Place FFmpeg tools in a `bin` folder beside the app or make them available on `PATH`. On Windows, binaries are typically named `ffmpeg.exe` and `ffplay.exe`.

## Legal notice

Use KYT Fetch only for content you have the right or permission to download, and follow applicable copyright laws and YouTube's Terms of Service.

