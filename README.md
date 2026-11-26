# JioSaavn API - Test Song Searching App

A lightweight local testing application for the [JioSaavnAPI](https://github.com/cyberboysumanjay/JioSaavnAPI).

## Setup & Location
- **Path:** `F:\jiosaavn-test`
- **Virtual Environment:** `F:\jiosaavn-test\venv`
- **Main Server:** `F:\jiosaavn-test\server.py`
- **Web UI:** `http://127.0.0.1:5000`

## Features
- **Search songs:** Search by song title, artist name, or album.
- **Audio playback:** In-browser audio player playing AAC 320kbps / 160kbps streams directly from Saavn CDN.
- **Media URLs:** View and copy decrypted `.mp4` audio stream URLs directly.
- **Inspect JSON:** Collapsible raw API response inspector for developer testing.
- **Direct Lookup:** Query by Song ID, JioSaavn song perma-URL, Album URL, or Playlist URL.
- **Lyrics fetch:** View song lyrics when available.

## How to Run

### Method 1: Double-click launcher
Double-click `run.bat` in `F:\jiosaavn-test\`. It will automatically launch the server and open `http://127.0.0.1:5000` in your browser.

### Method 2: Command Line
```powershell
cd F:\jiosaavn-test
.\venv\Scripts\python.exe server.py
```
Open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser.

## API Endpoints (for Testing)
- `GET /` — Interactive web interface
- `GET /song/?query=<name>&songdata=true&lyrics=false` — Search songs
- `GET /song/get/?id=<song_id>&lyrics=false` — Fetch song details by ID
- `GET /playlist/?query=<playlist_url>` — Fetch playlist
- `GET /album/?query=<album_url>` — Fetch album
- `GET /lyrics/?query=<song_id_or_url>` — Fetch lyrics
- `GET /api/health` — API health check
