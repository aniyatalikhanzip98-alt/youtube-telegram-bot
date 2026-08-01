# YouTube Downloader Telegram Bot

A personal Telegram bot for downloading permitted content from YouTube.

## Features

- Download videos in 360p, 480p, 720p, or 1080p
- Extract audio as MP3 in 128, 192, or 320 kbps
- Download all available tracks from regular YouTube playlists as separate MP3 files
- Download the first 1, 3, 5, or 10 tracks from YouTube Mix playlists
- Stop an active playlist download with the `/stop` command
- See estimated video file sizes before downloading
- Get a warning when a video is likely to exceed Telegram's 50 MB upload limit

## Requirements

- Python 3.11 or newer
- FFmpeg installed and available in `PATH`
- A Telegram bot token created with `@BotFather`

## Installation

1. Install [Python 3.11+](https://www.python.org/downloads/) and [FFmpeg](https://ffmpeg.org/download.html). Ensure that `python --version` and `ffmpeg -version` work in your terminal.
2. Create a virtual environment and install dependencies:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env` and add your token from `@BotFather`:

   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```

4. Run the bot:

   ```powershell
   python main.py
   ```

Send the bot a `youtube.com` or `youtu.be` link, then choose a format from the buttons.

> Follow YouTube's Terms of Service and applicable copyright laws. Use this bot only for content you are allowed to download.
