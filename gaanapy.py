"""
GaanaPy Integration Client for VibeTunes
Unofficial Gaana API Wrapper supporting track search, metadata extraction,
and AES stream URL decryption based on ZingyTomato/GaanaPy.
"""

import base64
import time
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from Crypto.Cipher import AES

class GaanaPyClient:
    def __init__(self):
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Referer": "https://gaana.com/"
        }
        # AES Master Key for Gaana stream decryption
        self.key = ("gy1t#b@jl(b" + chr(36) + "wtme").encode("utf-8")
        self.search_url = "https://gaana.com/apiv2?country=IN&page=0&secType=track&type=search&keyword="
        self.detail_url = "https://gaana.com/apiv2?type=songDetail&seokey="
        self._forbidden_until = 0.0

    def decrypt_link(self, encrypted_data: str) -> str:
        """Decrypts the encrypted stream URL payload from Gaana API."""
        try:
            encrypted_data = (encrypted_data or "").strip()
            if not encrypted_data or len(encrypted_data) < 20:
                return ""
            
            offset = int(encrypted_data[0])
            iv_raw = encrypted_data[offset:offset + 16]
            iv = iv_raw.encode("utf-8")
            
            cipher_text_b64 = encrypted_data[offset + 16:]
            cipher_bytes = base64.b64decode(cipher_text_b64)
            
            cipher = AES.new(self.key, AES.MODE_CBC, iv)
            decrypted = cipher.decrypt(cipher_bytes)
            
            # Remove PKCS#7 or standard padding
            padding_len = decrypted[-1]
            if 1 <= padding_len <= 16 and decrypted.endswith(bytes([padding_len]) * padding_len):
                decrypted = decrypted[:-padding_len]
                
            url = decrypted.decode("utf-8", errors="ignore").strip()
            return url
        except Exception:
            return ""

    def _fetch_track_detail(self, seo_key: str):
        """Fetches detailed track metadata and streaming link for a specific song seokey."""
        if time.time() < self._forbidden_until:
            return None
        try:
            url = f"{self.detail_url}{seo_key}"
            res = requests.post(url, headers=self.headers, timeout=3)
            if res.status_code == 403:
                self._forbidden_until = time.time() + 300.0
                return None
            if res.status_code != 200:
                return None
            data = res.json()
            tracks = data.get("tracks", [])
            if not tracks:
                return None
            
            t = tracks[0]
            track_id = t.get("track_id") or seo_key
            title = t.get("track_title") or t.get("title") or "Untitled"
            album = t.get("album_title") or ""
            artwork = t.get("artwork_large") or t.get("artwork_web") or t.get("artwork") or "/static/fallback_cover.svg"
            duration = str(t.get("duration") or "0")
            
            # Artist string
            artists_list = t.get("artist") or []
            artist_names = []
            if isinstance(artists_list, list):
                for a in artists_list:
                    if isinstance(a, dict) and a.get("name"):
                        artist_names.append(a.get("name"))
            artist_str = ", ".join(artist_names) if artist_names else "Unknown Artist"
            
            # Decrypt stream URL (prefer high / medium quality)
            urls_obj = t.get("urls") or {}
            raw_medium = urls_obj.get("medium", {}).get("message")
            raw_high = urls_obj.get("high", {}).get("message")
            raw_auto = urls_obj.get("auto", {}).get("message")
            
            stream_url = ""
            for raw_msg in [raw_high, raw_medium, raw_auto]:
                if raw_msg:
                    dec = self.decrypt_link(raw_msg)
                    if dec and ("http://" in dec or "https://" in dec):
                        stream_url = dec
                        break
                        
            if stream_url:
                # Upgrade to 128 / 320 for rich audio fidelity
                stream_url = stream_url.replace("64.mp4", "128.mp4")

            return {
                "id": f"gaana_{track_id}",
                "song": title,
                "title": title,
                "singers": artist_str,
                "primary_artists": artist_str,
                "album": album,
                "image": artwork,
                "media_url": stream_url,
                "media_preview_url": stream_url,
                "duration": duration,
                "has_lyrics": bool(t.get("lyrics_url")),
                "source": "gaana"
            }
        except Exception:
            return None

    def search_songs(self, query: str, limit: int = 12):
        """
        Searches Gaana for songs matching the query.
        Uses multi-threading to resolve track streaming links concurrently.
        """
        if not query or not query.strip() or time.time() < self._forbidden_until:
            return []

        clean_q = query.strip()
        search_endpoint = f"{self.search_url}{requests.utils.quote(clean_q)}"

        try:
            res = requests.post(search_endpoint, headers=self.headers, timeout=3)
            if res.status_code != 200:
                return []
                
            data = res.json()
            gd = (data.get("gr") or [{}])[0].get("gd", [])
            if not gd or not isinstance(gd, list):
                return []

            seo_keys = []
            for item in gd[:limit]:
                seo = item.get("seo")
                if seo:
                    seo_keys.append(seo)

            if not seo_keys:
                return []

            # Fetch details concurrently
            results = []
            with ThreadPoolExecutor(max_workers=min(8, len(seo_keys))) as executor:
                futures = {executor.submit(self._fetch_track_detail, seo): seo for seo in seo_keys}
                for future in as_completed(futures):
                    track = future.result()
                    if track and track.get("media_url"):
                        results.append(track)

            return results
        except Exception:
            return []

# Singleton instance
gaana_client = GaanaPyClient()
