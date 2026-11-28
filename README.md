# VibeTunes

[![GitHub Release](https://img.shields.io/github/v/release/ayantikmallick-arch/Vibetunes?color=f95738&style=flat-square)](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square)](LICENSE)
[![Python: 3.10+](https://img.shields.io/badge/Python-3.10+-3776ab.svg?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![Android: 7.0+](https://img.shields.io/badge/Android-7.0+-3ddc84.svg?style=flat-square&logo=android&logoColor=white)](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest)
[![Deployment: Vercel](https://img.shields.io/badge/Vercel-Deployed-000000.svg?style=flat-square&logo=vercel&logoColor=white)](https://vibetunes-six.vercel.app/)

VibeTunes is an open-source music player for web and Android, with multi-provider search, live song suggestions, synced lyrics, curated playlists, Firebase sign-in, and background playback.

---

## Live Web Application and Direct Downloads

* **Live Web App:** [https://vibetunes-six.vercel.app/](https://vibetunes-six.vercel.app/)
* **Web Music Player:** [https://vibetunes-six.vercel.app/app](https://vibetunes-six.vercel.app/app)
* **Direct Android APK Download (Latest v1.1.0):** [Download `vibetunes.apk`](https://github.com/ayantikmallick-arch/Vibetunes/releases/download/v1.1.0-android/vibetunes.apk)
* **GitHub Releases:** [View All Releases](https://github.com/ayantikmallick-arch/Vibetunes/releases)

---

## What's New in v1.1.0

- **Live horizontal song suggestions:** Matching rows appear below the search field and refresh for the current query. Selecting a row searches for that song; its play button resolves a playable stream and starts playback.
- **Mobile search controls:** The Search button aligns at the right edge when the field is empty, then shifts to make room for the clear button after text is entered.
- **Phone layouts:** Web and APK use compact touch-friendly suggestion rows and horizontal search results on narrow screens.
- **Multi-provider catalog:** Song search combines JioSaavn, Gaana, YouTube Music, and MusicBrainz results. LRCLIB supplies lyrics.
- **Optional Gemini features:** `GEMINI_API_KEY` enables typo correction for submitted searches, vibe recommendations, and playlist generation. Live typeahead skips AI correction to keep typing responsive.
- **Core app features:** Curated genre playlists, synced lyrics, Firebase sign-in, Vercel routing, and the MIT license remain included.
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
| **APK Size** | ~762 KiB |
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
3. Add a strong random SECRET value as a Vercel environment variable. Add
   GEMINI_API_KEY for typo correction on submitted searches, vibe recommendations,
   and playlist generation. Live typeahead intentionally bypasses Gemini.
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
