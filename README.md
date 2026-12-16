# VibeTunes

[![GitHub Release](https://img.shields.io/github/v/release/ayantikmallick-arch/Vibetunes?color=f95738&style=flat-square)](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square)](LICENSE)
[![Python: 3.10+](https://img.shields.io/badge/Python-3.10+-3776ab.svg?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![Android: 7.0+](https://img.shields.io/badge/Android-7.0+-3ddc84.svg?style=flat-square&logo=android&logoColor=white)](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest)
[![Deployment: Vercel](https://img.shields.io/badge/Vercel-Deployed-000000.svg?style=flat-square&logo=vercel&logoColor=white)](https://vibetunes-six.vercel.app/)

VibeTunes is an open-source music player for **Web**, **Android**, and **Windows**, with multi-provider search, live song suggestions, synced lyrics, curated playlists, Firebase sign-in, AI Mood DJ, and background playback.

---

## Live Web Application and Direct Downloads

* **Live Web App:** [https://vibetunes-six.vercel.app/](https://vibetunes-six.vercel.app/)
* **Web Music Player:** [https://vibetunes-six.vercel.app/app](https://vibetunes-six.vercel.app/app)
* **Direct Android APK Download (Latest v1.2.7):** [Download `vibetunes.apk`](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest/download/vibetunes.apk)
* **Direct Windows Installer Download (Latest v1.2.8):** [Download `VibeTunesSetup.exe`](https://github.com/ayantikmallick-arch/VibetunesWindows/releases/latest/download/VibeTunesSetup.exe) ([Windows Repo](https://github.com/ayantikmallick-arch/VibetunesWindows))
* **GitHub Releases:** [View All Releases](https://github.com/ayantikmallick-arch/Vibetunes/releases)

---

## What's New in v1.2.7 (Android & Web) / v1.2.8 (Windows)

- **Native-Style Background & Foreground YouTube Playback:** YouTube (`videoId`) tracks now play smoothly in the background on Android (keeping WebView renderer priority important, audio focus, and wake lock) while updating the player bar, Now Playing sheet, progress slider, synced lyrics, history, and notification controls natively on both Mobile and Web.
- **Unified Stream Resolution & Fast Search:** Two-phase waterfall resolves **JioSaavn and Gaana first** (~200–250ms direct MP4 hits with 403 fast-fail protection), then falls back to **YouTube Music API + `yt-dlp`** (and seamless YouTube IFrame playback if direct extraction is blocked), backed by in-flight deduplication, strict title/artist/modifier scoring, and race-free search pre-warming.
- **Unified Spotify-Style History & Artist Profiles:** Recent history & Search recents show played songs (`Song • Artist`) and searched artists (`Artist` with verified badge). Tap any artist to open their dedicated **Artist Profile** with one-tap sequential **Play**.
- **Zero-Cut Background Audio & Persistent Notification:** `MediaPlaybackService` with in-memory RAM stream buffer (`BufferedMediaDataSource`), `stopWithTask="false"`, and persistent notification controls across background transitions.
- **User-Controlled Resume & Non-Repeating Autoplay:** Restores your last played song paused on launch (with accurate seek restoration) and prevents repeats across queue and AI/vibe recommendations, with 20-second ahead next-track pre-buffering.
- **Windows Desktop & Setup Wizard (`v1.2.8`):** Full `.NET 8` + `WebView2` desktop app with `VibeTunesSetup.exe` installer, custom app icon, and browser-based Google & Phone OTP sign-in callbacks.
- **Rotato Multi-Provider AI Gateway & Lyrica+LRCLIB Lyrics:** Fast AI Mood DJ & playlist generation backed by Rotato, plus parallel synced lyrics racing LRCLIB, Lyrica, and JioSaavn.

---

## Core Features

- **Concurrent Catalog Search:** Searches supported music catalogs in parallel, merges duplicates, ranks relevant matches, and caches recent queries.
- **Curated Daily Playlists:** Click any browse banner to open a dedicated playlist view with hero header, "Play All" button, and daily track rotation without polluting the search bar.
- **Dynamic Synced Lyrics:** Real-time timestamped lyric playback with singing line highlighting and click-to-seek support.
- **Interactive Skeleton Loaders:** Shimmering native skeleton cards during track queries.
- **Responsive Layout:** Compact horizontal search rows and touch-friendly controls on phones, with expanded multi-column browse grids on larger screens.
- **Native Android APK:**
  - Immersive dark interface (`#090a0d`).
  - Native background audio playback with partial wake-lock support.
  - Hardware back-button handling with double-tap exit confirmation.
- **Legal and DMCA Disclaimers:** Open-source non-commercial educational architecture with clear takedown policies in [LEGAL.md](LEGAL.md).

---

## Android Application Specifications

| Attribute | Specification |
|---|---|
| **Package Name** | `Vibetunes.music` |
| **Target SDK** | Android 14 (API 34) |
| **Minimum SDK** | Android 7.0 (API 24) |
| **APK Size** | ~1.12 MB (v1.2.7) |
| **Architecture** | Universal (ARM, ARM64, x86, x86_64) |
| **Signing** | APK Signature Scheme v2 and v3 |

---

## Quick Start (Local Setup)

### Prerequisites
- Python 3.10 or higher
- Git

### Installation

1. **Clone the repository:**
   ```bash
   git clone https://github.com/ayantikmallick-arch/Vibetunes.git
   cd Vibetunes
   ```

2. **Create a virtual environment:**
   ```bash
   python -m venv venv
   # On Windows:
   .\venv\Scripts\activate
   # On macOS/Linux:
   source venv/bin/activate
   ```

3. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

4. **Launch the application:**
   ```bash
   python server.py
   ```
   Open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser.

---

## Deployment (Vercel)

Deploy the **VibeTunes repository** as one Flask application. Its backend
aggregates multiple music and synced-lyrics sources inside the Flask function
without needing separate Vercel projects.

1. Import `ayantikmallick-arch/Vibetunes` into Vercel and keep the project root
   at the repository root.
2. Select the **Flask** framework preset, or let Vercel detect `server.py` and
   the root `requirements.txt`.
3. Add Vercel environment variables (**Production**):
   - `SECRET`: strong random session secret
   - `GEMINI_API_KEY`: enables search typo correction, vibe recommendations, and playlist generation
   - `RESEND_API_KEY`: enables 6-digit email OTP verification for Email + Password sign-up
4. Deploy, then check `/api/health`, `/app`, `/login`, `/apk-google-auth`, and `/static/fallback_cover.svg`.

Static files used by Vercel live in public/static/; the same files are copied
there from static/ so python server.py continues to work locally.

**Persistence:** Vercel Functions do not provide durable local file storage.
The current user_sessions.json implementation is local-development storage;
search history and saved playback state need a persistent database to survive
production requests. Search and playback catalogs do not depend on that file.

---

## License

Distributed under the MIT License. See [LICENSE](LICENSE) for more information.
