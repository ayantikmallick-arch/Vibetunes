# VibeTunes

[![GitHub Release](https://img.shields.io/github/v/release/ayantikmallick-arch/Vibetunes?color=f95738&style=flat-square)](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square)](LICENSE)
[![Python: 3.10+](https://img.shields.io/badge/Python-3.10+-3776ab.svg?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![Android: 7.0+](https://img.shields.io/badge/Android-7.0+-3ddc84.svg?style=flat-square&logo=android&logoColor=white)](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest)
[![Deployment: Vercel](https://img.shields.io/badge/Vercel-Deployed-000000.svg?style=flat-square&logo=vercel&logoColor=white)](https://vibetunes-six.vercel.app/)

A modern, high-performance music streaming web application and companion Android APK featuring a unified multi-source catalog, synchronized dynamic lyrics, curated daily playlists, Firebase authentication, and native background playback.

---

## Live Web Application and Direct Downloads

* **Live Web App:** [https://vibetunes-six.vercel.app/](https://vibetunes-six.vercel.app/)
* **Web Music Player:** [https://vibetunes-six.vercel.app/app](https://vibetunes-six.vercel.app/app)
* **Direct Android APK Download (Latest v1.0.3):** [Download `vibetunes-v1.0.3.apk`](https://github.com/ayantikmallick-arch/Vibetunes/releases/download/v1.0.3/vibetunes-v1.0.3.apk)
* **GitHub Releases:** [View All Releases](https://github.com/ayantikmallick-arch/Vibetunes/releases)

---

## Release v1.0.3 Changelog and Improvements

- **Expanded Curated Playlists (327 Verified Hit Songs):** Populated all 12 browse genres (Bollywood Hits, Punjabi Pop, Romantic Melodies, Chill & Lo-Fi, Global Top 50, Hip-Hop Beats, Acoustic & Indie, 90s Retro Classics, Party & Dance, Devotional, Rock & Alternative, Night Moods) with 24–30 verified songs each, 500x500 artwork, and daily deterministic rotation.
- **Simultaneous Multi-Source Search & Conflict Merging:** Parallel 4-worker search engine that merges conflicting/duplicate results by normalized title and artist overlap, enriches missing album/duration/artwork metadata, and ranks by relevance and consensus.
- **Mobile Horizontal Search Cards:** Redesigned search results on mobile screens (`<= 640px`) and Android APK into sleek horizontal row cards with thumbnail, title, artist, album/language/duration metadata, heart toggle, and circular play button (while preserving the desktop grid on PC).
- **Firebase Authentication (Web & APK):** Integrated Google OAuth and Email/Password authentication on both the web client (`/login`) and inside the Android APK.
- **Vercel Serverless Routing Fix:** Configured clean Flask deployment routing so `/`, `/app`, `/login`, and `/api/*` resolve seamlessly in production.
- **MIT License & Privacy Hardening:** Added official `LICENSE` file, excluded sensitive config/keystore files via `.gitignore`, and sanitized all UI and metadata.

---

## Core Features

- **Concurrent Catalog Search:** Millisecond responses backed by in-memory caching and parallel conflict resolution.
- **Curated Daily Playlists:** Click any browse banner to open a dedicated playlist view with hero header, "Play All" button, and daily track rotation without polluting the search bar.
- **Dynamic Synced Lyrics:** Real-time timestamped lyric playback with singing line highlighting and click-to-seek support.
- **Interactive Skeleton Loaders:** Shimmering native skeleton cards during track queries.
- **Mobile-First Responsive Layout:** Adaptive horizontal search cards and dual-column browse grids for handheld devices, plus expanded multi-column layouts for desktop.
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
| **APK Size** | ~751 KB |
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

Deploy the **VibeTunes repository** as one Flask application. Its backend calls
JioSaavn, Gaana, YouTube Music, MusicBrainz, and LRCLIB; those provider APIs do
not need separate Vercel projects. The ytmusicapi dependency is installed from
the root requirements.txt and runs inside the Flask function.

1. Import ayantikmallick-arch/Vibetunes into Vercel and keep the project root
   at the repository root.
2. Select the **Flask** framework preset, or let Vercel detect server.py and
   the root requirements.txt.
3. Add SECRET as a Vercel environment variable. Add GEMINI_API_KEY only if
   you want Gemini-powered recommendations and playlist generation.
4. Deploy, then check /api/health, /app, /login, /song/?query=Arijit%20Singh,
   and /static/fallback_cover.svg.

Static files used by Vercel live in public/static/; the same files are copied
there from static/ so python server.py continues to work locally.

**Persistence:** Vercel Functions do not provide durable local file storage.
The current user_sessions.json implementation is local-development storage;
search history and saved playback state need a persistent database to survive
production requests. Search and playback catalogs do not depend on that file.

---

## License

Distributed under the MIT License. See [LICENSE](LICENSE) for more information.
