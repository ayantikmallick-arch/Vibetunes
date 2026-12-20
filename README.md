# VibeTunes

[![GitHub Release](https://img.shields.io/github/v/release/ayantikmallick-arch/Vibetunes?color=f95738&style=flat-square)](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square)](LICENSE)
[![Python: 3.10+](https://img.shields.io/badge/Python-3.10+-3776ab.svg?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![Android: 7.0+](https://img.shields.io/badge/Android-7.0+-3ddc84.svg?style=flat-square&logo=android&logoColor=white)](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest)
[![Deployment: Vercel](https://img.shields.io/badge/Vercel-Deployed-000000.svg?style=flat-square&logo=vercel&logoColor=white)](https://vibetunes-six.vercel.app/)

VibeTunes is an open-source music streaming and discovery application for **Web**, **Android**, and **Windows**, built with a modular metadata and streaming provider architecture, multilingual Indian and global catalog search, synced lyrics, AI Mood DJ, and background playback.

---

## Live Application & Downloads (v1.0.0 — First Release)

* **Live Web App:** [https://vibetunes-six.vercel.app/](https://vibetunes-six.vercel.app/)
* **Web Music Player:** [https://vibetunes-six.vercel.app/app](https://vibetunes-six.vercel.app/app)
* **Android APK (v1.0.0):** [Download `vibetunes.apk`](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest/download/vibetunes.apk)
* **Windows Installer:** [Download `VibeTunesSetup.exe`](https://github.com/ayantikmallick-arch/VibetunesWindows/releases/latest/download/VibeTunesSetup.exe) ([Windows Repo](https://github.com/ayantikmallick-arch/VibetunesWindows))
* **GitHub Releases:** [View Releases](https://github.com/ayantikmallick-arch/Vibetunes/releases)

---

## Features

- **Modular Metadata & Streaming Architecture (`providers/`):**
  - **Primary Metadata:** MusicBrainz API v2 (recordings, artists, albums, discographies, ISRCs, release dates, genres/tags) + Cover Art Archive + iTunes Search API, with optional Last.fm and official Spotify Web API metadata support.
  - **Streaming & Fallback:** Two-phase stream resolution prioritizing direct JioSaavn audio streams, with experimental YouTube Music (`ytmusicapi` / `yt-dlp` / `ytmusic-embed`) fallback and strict `TrackMatcher` confidence scoring.
- **Multilingual Indian & Global Discovery:** Supports Hindi, Bengali, English, Tamil, Telugu, Punjabi, and other regional catalogs across both native scripts and Romanized transliteration.
- **AI Mood DJ & Music Personality DNA:** Natural-language mood playlists and listening analytics powered by the Rotato AI gateway in a clean, cohesive dark interface.
- **Synced Lyrics & Queue Management:** Real-time timestamped lyrics (`LRCLIB`, `Lyrica`, and catalog sources), shuffle/repeat, queue management, liked songs, listening history, and artist profiles.
- **Cross-Platform Playback:** Responsive web player with buffering/error recovery, native Android background foreground service (`vibetunes.apk`), and Windows Desktop WebView2 app.

---

## Android Application Specifications

| Attribute | Specification |
|---|---|
| **Package Name** | `Vibetunes.music` |
| **Version** | `1.0.0` |
| **Target SDK** | Android 14 (API 34) |
| **Minimum SDK** | Android 7.0 (API 24) |
| **Architecture** | Universal (ARM, ARM64, x86, x86_64) |
| **Signing** | APK Signature Scheme v2 and v3 |

---

## Quick Start (Local Setup)

1. **Clone the repository:**
   ```bash
   git clone https://github.com/ayantikmallick-arch/Vibetunes.git
   cd Vibetunes
   ```

2. **Create a virtual environment and install dependencies:**
   ```bash
   python -m venv venv
   .\venv\Scripts\activate   # Windows
   pip install -r requirements.txt
   ```

3. **Run the server:**
   ```bash
   python server.py
   ```
   Open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser.

---

## Deployment (Vercel)

1. Import `ayantikmallick-arch/Vibetunes` into Vercel with the repository root as the project root.
2. Configure environment variables:
   - `SECRET`: Flask session secret
   - `GEMINI_API_KEY` / `ROTATO_BASE_URL`: AI Mood DJ & recommendations
   - `RESEND_API_KEY`: Email OTP verification
   - `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `LASTFM_API_KEY` *(optional)*: Additional metadata providers
3. Verify `/api/health` and `/api/providers/health` after deployment.

---

## Legal & License

Distributed under the MIT License. See [LICENSE](LICENSE) and [LEGAL.md](LEGAL.md) for details.
