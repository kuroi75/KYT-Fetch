# KYT Fetch

> A desktop app for searching YouTube, previewing videos, and downloading media as MP4 video or MP3 audio.

## About

**KYT Fetch** is a Python desktop application built with Tkinter and yt-dlp. It uses background threads for network and download work so the interface can remain responsive.

## Features

- Search YouTube by video/song name and show up to 10 results with channel and duration.
- Paste a YouTube video or playlist URL into the individual search bar. Playlist links load their videos into the results list so you can preview and choose an individual video.
- Preview video thumbnails in a consistent 16:9 display area. Hover playback uses FFplay in a separate muted window when FFplay is installed and available on PATH or in the app's `bin` folder.
- Download audio as MP3 at 192 kbps or video as MP4.
- Choose video quality: best available, up to 1080p, 720p, or 480p.
- New users default to video; the last selected audio/video format is remembered.
- When FFmpeg is unavailable, video downloads use a progressive format that does not require merging separate streams. FFmpeg is recommended for best-quality video merging and required for MP3 extraction.
- Add items to a queue, remove or clear queued items, import URLs from a text file, and download the queue sequentially.
- Bulk-download a multiline list of URLs or names. Choose audio or video; audio searches prefix each name with `audio ` before searching.
- Load and save the bulk list as `songs.txt`.
- Load a playlist URL in the Bulk Download dialog, review its videos, preview a selected entry, and download all or selected videos in the chosen format.
- Choose a download folder and view download progress, speed, ETA, and completion or failure status.
- Light and dark themes, centered dialogs, thumbnail loading with optional Pillow support, and saved preferences for theme, folder, format, and yt-dlp auto-update.
- Check for or automatically install yt-dlp updates in source installs. PyInstaller builds must be rebuilt to bundle an updated yt-dlp.

## Technologies

- Python and Tkinter
- yt-dlp for YouTube search, metadata, and downloads
- FFmpeg for stream merging and audio conversion
- Pillow (optional) for thumbnail display

## Project files

```text
KYT-Fetch/
├── gui.py
├── yt_engine.py
├── requirements.txt
├── readme  md.txt
├── songs.txt
└── playlist.txt
```

## Requirements

- Python 3.10 or newer
- Packages listed in `requirements.txt` (`yt-dlp[default]`)
- FFmpeg recommended for high-quality video merging and required for MP3 extraction
- FFplay (usually distributed with FFmpeg) for hover video playback

## Install and run

Install Python and ensure it is available on PATH. From the project folder, run:

```powershell
python -m pip install -r requirements.txt
python gui.py
```

FFmpeg can be placed in a `bin` folder beside the app or installed on PATH. On Windows, the executable names are normally `ffmpeg.exe` and `ffplay.exe`.

## Bulk list format

Use one video/song name or YouTube URL per line. Names are resolved using the first YouTube search result; selecting audio mode adds the `audio ` search prefix.

```text
Avicii - Wake Me Up
Imagine Dragons - Demons
https://www.youtube.com/watch?v=example
```

## Settings and saved data

Preferences are stored in the user's application data folder under `KYT Fetch`. Existing preferences and `songs.txt` from the former `KuroiYFetch` folder can still be read after the rename.

## Copyright and responsible use

Use KYT Fetch only for content you have the legal right or permission to download. Users are responsible for complying with applicable copyright laws, YouTube's Terms of Service, and creators' rights. The project is an educational learning project and does not encourage copyright infringement.

---

Made with Python by Kuroi.
