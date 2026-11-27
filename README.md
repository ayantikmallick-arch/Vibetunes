# VibeTunes

[![GitHub Release](https://img.shields.io/github/v/release/ayantikmallick-arch/Vibetunes?color=f95738&style=flat-square)](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg?style=flat-square)](LICENSE)
[![Python: 3.10+](https://img.shields.io/badge/Python-3.10+-3776ab.svg?style=flat-square&logo=python&logoColor=white)](https://python.org)
[![Android: 7.0+](https://img.shields.io/badge/Android-7.0+-3ddc84.svg?style=flat-square&logo=android&logoColor=white)](https://github.com/ayantikmallick-arch/Vibetunes/releases/latest)
[![Deployment: Vercel](https://img.shields.io/badge/Vercel-Deployed-000000.svg?style=flat-square&logo=vercel&logoColor=white)](https://vibetunesmusic.vercel.app/)

A modern, high-performance music streaming web application and companion Android APK featuring an ultra-fast global music catalog, synchronized dynamic lyrics, blurred picture backdrops, and native background playback.

---

## Live Web Application and Direct Downloads

* **Live Web App:** [https://vibetunesmusic.vercel.app/](https://vibetunesmusic.vercel.app/)
* **Direct Android APK Download (Latest v1.0.2):** [Download `vibetunes.apk`](https://github.com/ayantikmallick-arch/Vibetunes/raw/main/static/vibetunes.apk)
* **GitHub Releases:** [View Releases](https://github.com/ayantikmallick-arch/Vibetunes/releases)

---

## Release v1.0.2 Bug Fixes and Improvements

- **Dedicated Playlist View on Banner Click:** Clicking any genre banner (e.g. Romantic Melodies, Bollywood Hits, Punjabi Pop, Chill & Lo-Fi, Global Top 50) now directly opens a dedicated playlist view with a hero header, custom gradient background, "Play All" button, and track list, rather than polluting the search bar.
- **Daily Deterministic Track Rotation:** Every curated playlist rotates dynamically each day based on the calendar date, keeping playlists fresh every 24 hours.
- **Eliminated Search Bar Pollution:** Selecting browse cards no longer fills the search input or alters search history.
- **Vercel Serverless Routing Fix:** Aligned rewrite architecture and entry handlers in `vercel.json` and `api/index.py` to prevent 404 Not Found errors on production URLs.
- **Mobile Grid Stretch and Aspect Ratio Normalization:** Enforced strict 1:1 square aspect ratio (`aspect-ratio: 1 / 1; object-fit: cover;`) across all cards, guaranteeing 2 equal-sized cards per row without vertical elongation on all mobile screen sizes.
- **Removed All Emojis and Third-Party Badges:** Cleaned up all user-facing interfaces, loading screens, and cards to provide a polished, native streaming client experience.
- **Filtered Non-Music Spoken Audio:** Comprehensive blacklist and duration filters to exclude podcasts, language lessons, and meditation audio across all streams.
- **100% Active High-Resolution Artwork:** Replaced placeholder circles with verified 500x500 CDN artwork across quick picks, curated feeds, and suggested songs.

---

## Core Features

- **Concurrent Catalog Search:** Millisecond responses (<2ms) backed by in-memory caching.
- **Dynamic Synced Lyrics:** Real-time timestamped lyric playback with singing line highlighting and seek-to-second support.
- **Interactive Skeleton Loaders:** Shimmering native skeleton cards during track queries.
- **Mobile-First Responsive Layout:** Adaptive dual-column grid for handheld devices and expanded multi-column layout for tablets and desktops.
- **Real-Time Autocomplete:** Streaming search suggestions with cancellation debouncing.
- **Native Android APK:**
  - Immersive dark interface.
  - Native background audio playback with partial wake-lock support.
  - Hardware back-button handling with double-tap exit confirmation.
- **Legal and DMCA Disclaimers:** Non-commercial educational architecture with clear takedown policies.

---

## Android Application Specifications

| Attribute | Specification |
|---|---|
| **Package Name** | `com.vibetunes.app` |
| **Target SDK** | Android 14 (API 34) |
| **Minimum SDK** | Android 7.0 (API 24) |
| **APK Size** | ~640 KB |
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

The repository includes `vercel.json` configured for serverless Python deployment:

1. Import the repository into your Vercel team dashboard.
2. Ensure Framework Preset is set to "Other".
3. Deploy directly — Vercel reads `requirements.txt` and routes all requests through `api/index.py`.
