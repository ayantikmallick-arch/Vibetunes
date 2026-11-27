# VibeTunes 🎵

[![GitHub Release](https://img.shields.io/github/v/release/ayantikmallick-arch/Vibetunes?color=f95738&style=flat-square)](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square)](LICENSE)
[![Python: 3.10+](https://img.shields.io/badge/Python-3.10+-3776ab.svg?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![Android: 7.0+](https://img.shields.io/badge/Android-7.0+-3ddc84.svg?style=flat-square&logo=android&logoColor=white)](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest)
[![Deployment: Vercel](https://img.shields.io/badge/Vercel-Deployed-000000.svg?style=flat-square&logo=vercel&logoColor=white)](https://vibetunesmusic.vercel.app/)

A modern, open-source music streaming web client and companion Android application featuring a unified multi-provider catalog (JioSaavn & Gaana), synchronized lyrics, blurred picture backdrops, and native background playback.

---

## 🌐 Live Web Application & Direct Downloads

* **Live Web App:** [https://vibetunesmusic.vercel.app/](https://vibetunesmusic.vercel.app/)
* **Direct Android APK Download (Latest v1.0.1):** [Download `vibetunes-v1.0.1.apk`](https://github.com/ayantikmallick-arch/Vibetunes/releases/download/v1.0.1/vibetunes-v1.0.1.apk)
* **GitHub Releases:** [View All Releases](https://github.com/ayantikmallick-arch/Vibetunes/releases)

---

## 🚀 Release v1.0.1 Bug Fixes & Changelog

- **Fixed Mobile Grid Card Blowout:** Enforced `grid-template-columns: repeat(2, minmax(0, 1fr))` with `min-width: 0` and `overflow: hidden` on song cards. Song cards will never stretch horizontally or vertically beyond screen boundaries on any mobile device.
- **Removed Podcasts and Non-Music Spoken Audio:** Filtered out talk shows, language lessons, and meditation tracks (e.g. English Shadowing B1, Church of Nebula, Spacewoman) across search and discovery feeds.
- **Category Query Mapping:** Mapped generic UI category pills ("Discover Songs", "Trending Hits", etc.) to authentic music search queries ("Top Bollywood Hits 2024", "Trending Hindi Songs") to ensure only high-energy songs appear in crates.
- **Restored 100% Active Song Banners:** Replaced expired blob seed URLs with verified, high-resolution 500x500 CDN artwork for all quick picks and suggested tracks, eliminating fallback placeholder circles.
- **Native Android APK v1.0.1:** Updated APK build signed with APK Signature Scheme v2/v3 and packed into GitHub Releases.

---

## ✨ Features

- **Simultaneous Multi-Provider Search:** Concurrent parallel querying across **MusicBrainz**, **JioSaavn** (320kbps streams), and **GaanaPy** with in-memory millisecond caching (<2ms on cache).
- **LRCLIB Dynamic Synced Lyrics:** Real-time timestamped LRC lyric playback with active singing line highlighting, smooth auto-scroll, and interactive click-to-seek directly to that second.
- **Interactive Equalizer & Skeleton Loaders:** Pulsing 5-bar visualizer soundwaves and animated shimmering skeleton cards while tracks fetch in parallel.
- **Mobile-First Layout:** Designed for handheld devices with 2 backdrop quick-picks in a row and a dual-column touch card grid.
- **As-You-Type Search:** Real-time autocomplete suggestions sorted by streaming popularity with debounced cancellation to eliminate race conditions.
- **Synchronized Lyrics:** Live time-synced lyrics viewer integrated directly into the playback drawer.
- **Native Android APK:**
  - Fullscreen immersive dark interface (`#090a0d`).
  - Native background audio playback with partial wake-lock support.
  - Native back-button navigation with double-tap exit confirmation.
- **DMCA & Legal Compliance:** Open-source educational tool with clear takedown notices.

---

## 📱 Android Application Specifications

| Attribute | Specification |
|---|---|
| **Package Name** | `com.vibetunes.app` |
| **Target SDK** | Android 14 (API 34) |
| **Minimum SDK** | Android 7.0 (API 24) |
| **APK Size** | ~583 KB (Ultra-lightweight) |
| **Architecture** | Universal (ARM, ARM64, x86, x86_64) |
| **Signing** | APK Signature Scheme v2 & v3 |

---

## 🚀 Quick Start (Local Setup)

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

## ☁️ Deployment (Vercel)

The repository is configured out-of-the-box for serverless deployment on Vercel:

1. Import the repository into your Vercel team dashboard.
2. The included [`vercel.json`](vercel.json) routes requests to [`api/index.py`](api/index.py) using the Python serverless runtime.
3. Static files are served directly from [`static/`](static/) via edge CDN.

---

## 🔐 Firebase Authentication Setup

To link Firebase Authentication (Google Sign-In / Email Auth) to the Android APK:

1. Register `com.vibetunes.app` in your Firebase Console project.
2. Add your SHA-1 and SHA-256 certificate fingerprints in **Project Settings > General**:
   * **SHA-1:** `F1:2B:78:1C:B9:1E:31:A8:C5:9B:6C:9C:93:A6:D7:57:84:01:A1:A9`
   * **SHA-256:** `1D:B8:74:60:BA:53:84:27:72:30:40:97:84:38:3D:D2:04:CD:E4:D7:1B:0B:6D:B6:5F:78:8C:EA:03:3A:C4:51`
3. Enable **Email/Password** and **Google** under **Authentication > Sign-in method**.
4. Configure your client credentials in the app settings.

---

## 📜 Legal & Fair Use Notice

VibeTunes is an open-source, non-commercial software client created exclusively for educational research and interface experimentation. 

- VibeTunes does not host, store, cache, upload, or own any copyrighted media files on its servers.
- All media streams and metadata are resolved dynamically from public third-party endpoints without DRM modification.
- In accordance with 17 U.S.C. § 512 (DMCA), copyright owners may submit takedown requests to `copyright@vibetunes.app` or open a GitHub issue. Legitimate requests are fulfilled within 24–48 hours.

For full details, please refer to [LEGAL.md](LEGAL.md).

---

## 📄 License

Distributed under the [MIT License](LICENSE).
