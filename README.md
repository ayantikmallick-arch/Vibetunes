# VibeTunes

[![GitHub Release](https://img.shields.io/github/v/release/ayantikmallick-arch/Vibetunes?color=f95738&style=flat-square)](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square)](LICENSE)
[![Python: 3.10+](https://img.shields.io/badge/Python-3.10+-3776ab.svg?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![Android: 7.0+](https://img.shields.io/badge/Android-7.0+-3ddc84.svg?style=flat-square&logo=android&logoColor=white)](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest)
[![iOS: 14.0+](https://img.shields.io/badge/iOS-14.0+-000000.svg?style=flat-square&logo=apple&logoColor=white)](https://github.com/ayantikmallick-arch/Vibetunes/releases/tag/v1.1.1-ios)
[![Deployment: Vercel](https://img.shields.io/badge/Vercel-Deployed-000000.svg?style=flat-square&logo=vercel&logoColor=white)](https://vibetunes-six.vercel.app/)

VibeTunes is an open-source music player for web and Android, with multi-provider search, live song suggestions, synced lyrics, curated playlists, Firebase sign-in, and background playback.

---

## Live Web Application and Direct Downloads

* **Live Web App:** [https://vibetunes-six.vercel.app/](https://vibetunes-six.vercel.app/)
* **Web Music Player:** [https://vibetunes-six.vercel.app/app](https://vibetunes-six.vercel.app/app)
* **Direct Android APK Download (Latest v1.1.1):** [Download `vibetunes.apk`](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest/download/vibetunes.apk)
* **Direct iOS IPA Download (Separate Release v1.1.1-ios):** [Download `VibeTunes.ipa`](https://github.com/ayantikmallick-arch/Vibetunes/releases/download/v1.1.1-ios/VibeTunes.ipa) *(sideload via AltStore / Sideloadly / TrollStore)*
* **GitHub Releases:** [View All Releases](https://github.com/ayantikmallick-arch/Vibetunes/releases)

---

## What's New in v1.0.9

- **Native Android Foreground Audio Engine:** Plays direct audio streams natively via `MediaPlayer` inside a foreground service with Wi-Fi lock and partial wake-lock support — zero stuttering or cutting when switching apps, changing tabs, or typing.
- **Persistent Notification & Lock-Screen Controls:** Live song artwork, duration/progress scrubber, and working Previous / Play-Pause / Next buttons synced with the fullscreen Now Playing screen.
- **Spotify-Style `+` FIFO Queue & Save to Play Later:** Tap `+` on any song row or card to queue tracks in exact order right after the current song, open the **Queue & Play Later** modal anytime, or save tracks for later listening.
- **Google Login, Account Dashboard & Custom Playlists:** Sign in with Google (or Email + Password with OTP verification) to unlock your **Account** tab, create custom playlists with uploaded cover images, view Recently Played, and sync your library.
- **In-App Auto-Update:** Checks GitHub Releases by semantic version and downloads & installs updates directly inside the app (with background download and Cancel support).
- **Gemini + Acoustic/Mood Vibe Engine:** Combines Gemini AI, radio co-occurrence, and weighted cosine similarity (energy, happiness, rhythm, acousticness, tempo) with pre-fetched next tracks for instant switching.
- **Mobile & Desktop Web Optimizations:** Pinned horizontal playback bar, modern 5-bar green spectrum visualizer (`#1ed760`), `MediaSession` lock-screen controls, and resilient HLS playback.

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
| **APK Size** | ~913 KiB (v1.0.9) |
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
