"""Intelligent multilingual track matching & confidence scoring for VibeTunes."""

from __future__ import annotations

import re
import unicodedata
from typing import Iterable, List, Optional, Tuple


_VERSION_MODIFIERS = (
    "lofi",
    "lo-fi",
    "slowed",
    "reverb",
    "remix",
    "karaoke",
    "instrumental",
    "cover",
    "8d",
    "mashup",
    "ringtone",
    "unplugged",
    "acoustic",
    "live",
    "sped up",
    "nightcore",
)

_PAREN_NOISE_RE = re.compile(
    r"(\(|\[)\s*(from\s+[^)\]]+|official[^)\]]*|lyrics?[^)\]]*|video[^)\]]*|audio[^)\]]*|full\s+song[^)\]]*|feat\.?[^)\]]*|ft\.?[^)\]]*)(\)|\])",
    re.IGNORECASE,
)


def clean_track_title(name: str) -> str:
    if not name:
        return ""
    cleaned = _PAREN_NOISE_RE.sub("", name)
    cleaned = re.sub(r"\s*[-|]\s*(official\s+(music\s+)?video|lyric\s+video|audio|full\s+song)\s*$", "", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip() or name.strip()


def normalize_text(text: str, phonetic: bool = False) -> str:
    if not text:
        return ""
    s = unicodedata.normalize("NFKC", text).lower().strip()
    # Keep ASCII letters/digits and Indic Unicode script ranges so native-script searches stay intact
    s = re.sub(r"[^\w\s\u0900-\u097F\u0980-\u09FF\u0A00-\u0A7F\u0A80-\u0AFF\u0B80-\u0BFF\u0C00-\u0C7F\u0C80-\u0CFF\u0D00-\u0D7F]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if phonetic and re.search(r"[a-z]", s):
        # Romanized Indian transliteration normalization (e.g. arijit/arijeet, khoon/khun, pyaar/pyar)
        s = re.sub(r"aa+", "a", s)
        s = re.sub(r"ee+", "i", s)
        s = re.sub(r"oo+", "u", s)
        s = s.replace("ph", "f").replace("sh", "s").replace("kh", "k").replace("gh", "g").replace("bh", "b").replace("th", "t").replace("dh", "d")
        s = s.replace("w", "v").replace("z", "j")
        s = re.sub(r"([a-z])\1+", r"\1", s)
    return s


def extract_artist_tokens(artist: str) -> List[str]:
    if not artist:
        return []
    low = normalize_text(artist)
    if low in ("artist", "unknown artist", "various artists", "va"):
        return []
    stop = {"artist", "feat", "ft", "featuring", "and", "the", "with", "topic", "official", "vevo"}
    return [w for w in re.findall(r"[\w\u0900-\u0D7F]{2,}", low) if w not in stop]


class TrackMatcher:
    """Scores candidate tracks against a target recording using ISRC, title, artist, album, duration, and version."""

    MIN_ACCEPT_SCORE = 70

    @classmethod
    def score(
        cls,
        cand_title: str,
        cand_artist: str = "",
        cand_duration_sec: int = 0,
        target_title: str = "",
        target_artist: str = "",
        target_duration_sec: int = 0,
        cand_album: str = "",
        target_album: str = "",
        cand_isrc: str = "",
        target_isrc: str = "",
    ) -> int:
        # Exact ISRC match is definitive
        if target_isrc and cand_isrc and target_isrc.strip().upper() == cand_isrc.strip().upper():
            return 200

        ct_clean = clean_track_title(cand_title)
        tt_clean = clean_track_title(target_title)
        ct_norm = normalize_text(ct_clean)
        tt_norm = normalize_text(tt_clean)
        if not ct_norm or not tt_norm:
            return -100

        score = 0
        if ct_norm == tt_norm:
            score += 100
        else:
            ct_phon = normalize_text(ct_clean, phonetic=True)
            tt_phon = normalize_text(tt_clean, phonetic=True)
            if ct_phon and tt_phon and ct_phon == tt_phon:
                score += 90
            else:
                tt_words = [w for w in tt_norm.split() if len(w) > 1]
                ct_words = set(ct_norm.split())
                if tt_words and all(w in ct_words for w in tt_words):
                    score += 75
                elif len(tt_norm) >= 6 and re.search(rf"\b{re.escape(tt_norm)}\b", ct_norm):
                    score += 55
                elif len(ct_norm) >= 6 and len(ct_words) >= max(2, int(len(tt_words) * 0.7)) and re.search(rf"\b{re.escape(ct_norm)}\b", tt_norm):
                    score += 50
                else:
                    # Try phonetic word overlap for Romanized spelling differences
                    tt_pwords = [w for w in tt_phon.split() if len(w) > 1]
                    ct_pwords = set(ct_phon.split())
                    if tt_pwords and all(w in ct_pwords for w in tt_pwords):
                        score += 70
                    else:
                        return -100

        # Version / modifier guard (avoid returning lofi/slowed/remix/cover/live unless requested)
        for mod in _VERSION_MODIFIERS:
            if mod in ct_norm and mod not in tt_norm:
                score -= 140

        # Artist match
        a_tokens = extract_artist_tokens(target_artist)
        if a_tokens:
            ca_norm = normalize_text(cand_artist)
            ca_phon = normalize_text(cand_artist, phonetic=True)
            hits = sum(1 for tok in a_tokens if tok in ca_norm or normalize_text(tok, phonetic=True) in ca_phon)
            if hits > 0:
                score += min(60, hits * 35)
            else:
                score -= 120

        # Album bonus
        if target_album and cand_album:
            ta_alb = normalize_text(target_album)
            ca_alb = normalize_text(cand_album)
            if ta_alb and ca_alb and (ta_alb == ca_alb or ta_alb in ca_alb or ca_alb in ta_alb):
                score += 15

        # Duration match
        if target_duration_sec > 0 and cand_duration_sec > 0:
            diff = abs(target_duration_sec - cand_duration_sec)
            if diff <= 5:
                score += 30
            elif diff <= 12:
                score += 10
            elif diff > 25:
                score -= 50

        return score

    @classmethod
    def confidence_from_score(cls, raw_score: int) -> float:
        if raw_score <= 0:
            return 0.0
        return round(min(1.0, raw_score / 160.0), 3)
