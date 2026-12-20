// VibeTunes Mobile & Web Universal API Client
// Connects simultaneously to high-speed streaming and metadata endpoints.

const PROVIDER_JIOSAAVN = 'https://jio-saavn-api-alpha.vercel.app';
const VIBETUNES_BACKEND = (window.VIBETUNES_API_BASE || (location.protocol === 'http:' || location.protocol === 'https:' ? location.origin : 'https://vibetunes-six.vercel.app')).replace(/\/$/, '');
const PROVIDER_GAANA = 'https://gaana-py-six.vercel.app';
const PROVIDER_MUSICBRAINZ = 'https://musicbrainz.org/ws/2';
const PROVIDER_LRCLIB = 'https://lrclib.net/api';

// In-memory client cache for millisecond instantaneous responses
const CLIENT_SEARCH_CACHE = new Map();
const CLIENT_SEARCH_CACHE_TTL = 5 * 60 * 1000;
const CLIENT_LYRICS_CACHE = new Map();

// Comprehensive blacklist to eliminate podcasts, talks, sermons, and non-music audio
const NON_MUSIC_KEYWORDS = [
  'podcast', 'shadowing', 'lesson', 'episode', 'audiobook',
  'meditation', 'spoken', 'lecture', 'satsang', 'katha',
  'motivation', 'church of nebula', 'spacewoman', 'hypnosis',
  'sound effect', 'white noise', 'sleep sound', 'binaural',
  'english shadowing', 'study with me', 'ambient noise',
  'affirmation', 'guided sleep', 'asmr', 'frequency 432',
  'b1', 'b2', 'c1', 'intermediate english', 'flute redone',
  'summer session', 'yoga music', 'relaxation ambient',
  'karaoke', 'originally performed by', 'originally perfomed by',
  'instrumental version', 'piano instrumental', 'marimba instrumental',
  'zzang karaoke', 'cover songs collective', 'rock a bye',
  'lullaby', 'music box', 'ringtone', 'backing track', 'minus one'
];

// Query mapping to prevent searching literal UI category labels
const CATEGORY_QUERY_MAP = {
  'discover songs': 'Top Bollywood Hits 2024',
  'discover': 'Top Bollywood Hits 2024',
  'trending hits': 'Trending Hindi Songs',
  'trending': 'Trending Hindi Songs',
  'bollywood romance': 'Romantic Hindi Hits',
  'punjabi hits': 'Top Punjabi Hits',
  'punjabi': 'Top Punjabi Hits',
  'global hits': 'Global Top Billboard Hits',
  'global': 'Global Top Billboard Hits',
  'chill & lo-fi': 'Bollywood Lofi Chill',
  'lofi': 'Bollywood Lofi Chill',
  'chill': 'Bollywood Lofi Chill',
  'acoustic & indie': 'Indian Acoustic Indie',
  'indie': 'Indian Acoustic Indie'
};

function isPodcastOrNonMusic(item) {
  const title = (item.title || item.song || '').toLowerCase();
  const album = (item.album || '').toLowerCase();
  let artist = '';
  if (typeof item.artists === 'string') artist = item.artists;
  else if (Array.isArray(item.artists)) artist = item.artists.map(a => typeof a === 'string' ? a : (a.name || '')).join(' ');
  else if (item.primary_artists) artist = item.primary_artists;
  else if (item.singers) artist = item.singers;
  artist = artist.toLowerCase();

  for (const kw of NON_MUSIC_KEYWORDS) {
    if (title.includes(kw) || album.includes(kw) || artist.includes(kw)) {
      return true;
    }
  }
  const dur = parseInt(item.duration || 0);
  if (dur > 660 || (dur > 0 && dur < 45)) {
    return true;
  }
  return false;
}

class VibeTunesAPI {
  constructor() {
    this.currentAbort = null;
    this.suggestionAbort = null;
  }

  // Unified simultaneous search across JioSaavn, Gaana, and MusicBrainz
  async searchSongs(query, limit = 20, options = {}) {
    if (!query || !query.trim()) return [];
    const trimmed = query.trim();
    const mapped = CATEGORY_QUERY_MAP[trimmed.toLowerCase()] || trimmed;
    const smart = options && options.smart ? 'true' : 'false';

    // Millisecond cache return
    const cacheKey = `${mapped.toLowerCase()}_smart_${smart}`;
    const cached = CLIENT_SEARCH_CACHE.get(cacheKey);
    if (cached && Date.now() - cached.createdAt < CLIENT_SEARCH_CACHE_TTL) {
      return cached.tracks.slice(0, limit);
    }
    if (cached) CLIENT_SEARCH_CACHE.delete(cacheKey);

    if (this.currentAbort) {
      this.currentAbort.abort();
    }
    this.currentAbort = new AbortController();
    const signal = this.currentAbort.signal;

    // Simultaneous Multi-Source Execution across ALL APIs in parallel for maximum speed & playability
    const cleanQ = mapped.replace(/\([^)]*\)|\[[^\]]*\]/g, ' ').replace(/\b(full song|official video|official audio|lyrics|lyrical|4k|hd|video|audio|feat\.?|ft\.?)\b/gi, ' ').replace(/\s+/g, ' ').trim();
    const qWords = cleanQ.split(' ').filter(Boolean);
    const shortQ = qWords.length > 4 ? qWords.slice(0, 4).join(' ') : (cleanQ.toLowerCase() !== mapped.toLowerCase() ? cleanQ : '');

    const withTimeout = (promise, ms = 3800) => Promise.race([
      promise,
      new Promise(resolve => setTimeout(() => resolve([]), ms))
    ]);

    const [uniRes, uniShortRes, jioDirectRes, jioRes, gaanaRes, mbRes] = await Promise.allSettled([
      withTimeout(this._fetchUnifiedBackend(mapped, signal, smart), 4200),
      shortQ ? withTimeout(this._fetchUnifiedBackend(shortQ, signal, smart), 3800) : Promise.resolve([]),
      withTimeout(this._fetchJioSaavnDirect(mapped, signal), 3500),
      withTimeout(this._fetchJioSaavn(mapped, signal), 3500),
      withTimeout(this._fetchGaana(mapped, signal), 3500),
      withTimeout(this._fetchMusicBrainz(mapped, signal), 3200)
    ]);

    const uniTracks = [
      ...(uniRes.status === 'fulfilled' ? uniRes.value : []),
      ...(uniShortRes.status === 'fulfilled' ? uniShortRes.value : [])
    ];
    const jioTracks = [
      ...(jioDirectRes.status === 'fulfilled' ? jioDirectRes.value : []),
      ...(jioRes.status === 'fulfilled' ? jioRes.value : [])
    ];
    const gaanaTracks = gaanaRes.status === 'fulfilled' ? gaanaRes.value : [];
    const mbTracks = mbRes.status === 'fulfilled' ? mbRes.value : [];

    let merged = [];
    let seenKeys = new Map(); // normalized title + primary artist -> index

    const addTrack = (track) => {
      const norm = this._normalizeTitle(track.title);
      if (!norm) return;
      const artistFirst = ((track.artist || track.primary_artists || '').toLowerCase().match(/[a-z0-9]+/) || [''])[0];
      const dedupKey = `${norm}::${artistFirst}`;
      if (seenKeys.has(dedupKey)) {
        const idx = seenKeys.get(dedupKey);
        if (!merged[idx].media_url && track.media_url) {
          merged[idx].media_url = track.media_url;
          merged[idx].isHls = track.isHls;
        }
        if (!merged[idx].videoId && track.videoId) merged[idx].videoId = track.videoId;
        if (!merged[idx].album && track.album) merged[idx].album = track.album;
        if (!merged[idx].duration && track.duration) merged[idx].duration = track.duration;
        if (!merged[idx].language && track.language) merged[idx].language = track.language;
        if ((track.play_count || 0) > (merged[idx].play_count || 0)) merged[idx].play_count = track.play_count;
        if ((!merged[idx].image || merged[idx].image.includes('fallback')) && track.image) merged[idx].image = track.image;
        return;
      }
      seenKeys.set(dedupKey, merged.length);
      merged.push(track);
    };

    // Merge unified server-ranked catalog first, then enrich/expand with direct providers
    uniTracks.forEach(addTrack);
    jioTracks.forEach(addTrack);
    gaanaTracks.forEach(addTrack);
    mbTracks.forEach(t => { if (merged.length < limit) addTrack(t); });

    // Sort by popularity (play_count) + playable availability
    const popScore = (t, idx) => {
      const pc = Math.max(0, parseInt(t.play_count || 0));
      const pop = pc > 0 ? Math.log10(pc + 1) * 5.0 : 0;
      const playBonus = t.media_url ? 12.0 : 0;
      const orderBonus = Math.max(0, 45 - idx) * 0.35;
      return pop + playBonus + orderBonus;
    };
    merged = merged
      .map((t, idx) => ({ t, s: popScore(t, idx) }))
      .sort((a, b) => b.s - a.s)
      .map(x => x.t);

    if (merged.length > 0) {
      CLIENT_SEARCH_CACHE.set(cacheKey, { createdAt: Date.now(), tracks: merged });
    }
    return merged.slice(0, limit);
  }

  async resolvePlayableStream(track) {
    const rawTitle = (track && (track.title || track.song) || '').trim();
    const rawArtist = (track && (track.artist || track.primary_artists || track.singers) || '').trim();
    const videoId = (track && track.videoId ? String(track.videoId).trim() : '');
    const targetDur = parseInt(track && track.duration || 0) || 0;
    const cleanTitle = rawTitle
      .replace(/\(from\s+[^)]+\)/gi, '')
      .replace(/\[from\s+[^\]]+\]/gi, '')
      .replace(/\(official[^)]*\)/gi, '')
      .replace(/\[official[^\]]*\]/gi, '')
      .replace(/\(lyrics?[^)]*\)/gi, '')
      .trim() || rawTitle;
    const primaryArtist = rawArtist.split(',')[0].trim();
    const q = `${cleanTitle} ${primaryArtist}`.trim();
    if (!q && !videoId) return '';
    const cacheKey = `${videoId}|${cleanTitle.toLowerCase()}|${primaryArtist.toLowerCase()}|${targetDur}`;
    if (!this._resolvedStreamCache) this._resolvedStreamCache = new Map();
    if (!this._inFlightResolves) this._inFlightResolves = new Map();
    const cachedHit = this._resolvedStreamCache.get(cacheKey);
    if (cachedHit && (Date.now() - cachedHit.ts < 300000)) return cachedHit.url;
    if (this._inFlightResolves.has(cacheKey)) return this._inFlightResolves.get(cacheKey);

    const sig = new AbortController().signal;
    const targetTitle = this._normalizeTitle(cleanTitle);
    const targetWords = targetTitle.split(/\s+/).filter(w => w.length > 1);
    const artistTokens = (rawArtist.toLowerCase().match(/[a-z0-9]{2,}/g) || []).filter(w => w !== 'artist' && w !== 'feat' && w !== 'ft' && w !== 'various');
    const badMods = ['lofi', 'slowed', 'reverb', 'remix', 'karaoke', 'instrumental', 'cover', '8d', 'mashup', 'ringtone'];

    const scoreCandidate = (t) => {
      if (!t || !t.media_url || isPodcastOrNonMusic(t)) return -100;
      const candTitle = this._normalizeTitle(t.title || t.song || '');
      if (!candTitle || !targetTitle) return -100;
      let sc = 0;
      if (candTitle === targetTitle) {
        sc += 100;
      } else {
        const candWords = new Set(candTitle.split(/\s+/));
        if (targetWords.length && targetWords.every(w => candWords.has(w))) {
          sc += 75;
        } else if (targetTitle.length >= 6 && candTitle.includes(targetTitle)) {
          sc += 55;
        } else if (candTitle.length >= 6 && candWords.size >= Math.max(2, Math.floor(targetWords.length * 0.7)) && targetTitle.includes(candTitle)) {
          sc += 50;
        } else {
          return -100;
        }
      }
      for (const mod of badMods) {
        if (candTitle.includes(mod) && !targetTitle.includes(mod)) sc -= 140;
      }
      if (artistTokens.length > 0) {
        const candArtist = (t.artist || t.primary_artists || t.singers || '').toLowerCase();
        const hits = artistTokens.filter(tok => candArtist.includes(tok)).length;
        sc += hits > 0 ? Math.min(60, hits * 35) : -120;
      }
      const cd = parseInt(t.duration || 0) || 0;
      if (targetDur > 0 && cd > 0) {
        const diff = Math.abs(targetDur - cd);
        if (diff <= 5) sc += 30;
        else if (diff <= 12) sc += 10;
        else if (diff > 25) sc -= 50;
      }
      return sc;
    };

    const pickMatch = (pool) => {
      if (!Array.isArray(pool) || !pool.length) return '';
      let bestUrl = '';
      let bestSc = 69; // strict threshold so wrong songs are never returned
      for (const t of pool) {
        const sc = scoreCandidate(t);
        if (sc > bestSc) {
          bestSc = sc;
          bestUrl = t.media_url;
        }
      }
      return bestUrl;
    };

    const resolveViaBackend = async () => {
      const resp = await fetch(
        `${VIBETUNES_BACKEND}/api/stream/resolve?title=${encodeURIComponent(cleanTitle)}&artist=${encodeURIComponent(primaryArtist)}&videoId=${encodeURIComponent(videoId)}&duration=${targetDur}`,
        { signal: sig }
      );
      const data = await resp.json().catch(() => null);
      if (data && data.videoId && track && !track.videoId) {
        track.videoId = data.videoId;
      }
      if (resp.ok && data && data.status && data.media_url) return data.media_url;
      throw new Error('empty-backend-stream');
    };

    const raceList = async (promiseFn) => {
      const list = await promiseFn();
      const u = pickMatch(list);
      if (u) return u;
      throw new Error('no-match');
    };

    const withDeadline = (p, ms = 5500) => Promise.race([
      p,
      new Promise((_, rej) => setTimeout(() => rej(new Error('timeout')), ms))
    ]);

    const resolvePromise = (async () => {
      try {
        const fastCalls = [
          withDeadline(raceList(() => this._fetchJioSaavnDirect(q, sig)), 1500),
          withDeadline(raceList(() => this._fetchJioSaavn(q, sig)), 1500),
          withDeadline(raceList(() => this._fetchUnifiedBackend(q, sig)), 1800)
        ];
        if (!videoId) {
          fastCalls.push(withDeadline(raceList(() => this._fetchGaana(q, sig)), 1000));
          fastCalls.push(withDeadline(resolveViaBackend(), 3800));
        } else {
          fastCalls.push(withDeadline(resolveViaBackend(), 1500));
        }
        const url = await Promise.any(fastCalls);
        if (url) this._resolvedStreamCache.set(cacheKey, { ts: Date.now(), url });
        return url;
      } catch (_) {
        return '';
      } finally {
        this._inFlightResolves.delete(cacheKey);
      }
    })();
    this._inFlightResolves.set(cacheKey, resolvePromise);
    return resolvePromise;
  }

  _normalizeTitle(t) {
    if (!t) return '';
    return t.toLowerCase().replace(/\(from\s+[^)]+\)/gi, '').replace(/\[from\s+[^\]]+\]/gi, '').replace(/[^\w\s]/gi, '').trim();
  }

  async _fetchUnifiedBackend(query, signal, smart = 'false') {
    try {
      const resp = await fetch(`${VIBETUNES_BACKEND}/song/?query=${encodeURIComponent(query)}&songdata=true&lyrics=false&smart=${smart}`, { signal });
      if (!resp.ok) return [];
      const data = await resp.json();
      if (!Array.isArray(data)) return [];
      return data.filter(item => !isPodcastOrNonMusic(item)).map(item => ({
        id: item.id,
        videoId: item.videoId || '',
        title: item.song || item.title || 'Untitled',
        artist: item.primary_artists || item.singers || item.artist || 'Artist',
        album: item.album || '',
        language: item.language || '',
        duration: parseInt(item.duration || 0),
        play_count: parseInt(item.play_count || 0),
        image: (item.image || '').replace('150x150', '500x500').replace('50x50', '500x500'),
        media_url: item.media_url || '',
        isHls: (item.media_url || '').includes('.m3u8')
      })).filter(t => t.title);
    } catch (e) {
      return [];
    }
  }

  async getRandomFeed(category = '') {
    try {
      const suffix = category ? `?category=${encodeURIComponent(category)}` : '';
      const resp = await fetch(`${VIBETUNES_BACKEND}/api/songs/random-feed${suffix}`);
      if (!resp.ok) return [];
      const data = await resp.json();
      return Array.isArray(data.songs)
        ? data.songs.map(item => ({
            ...item,
            title: item.song || item.title || 'Untitled',
            artist: item.primary_artists || item.singers || item.artist || 'Artist',
            duration: parseInt(item.duration || 0),
            image: (item.image || '').replace('150x150', '500x500').replace('50x50', '500x500'),
            media_url: item.media_url || '',
            isHls: (item.media_url || '').includes('.m3u8')
          })).filter(item => item.title)
        : [];
    } catch (e) {
      return [];
    }
  }

  async getCategorySongs(category) {
    const query = category === 'Trending Hits' ? 'Trending Songs' : category;
    const songs = await this._fetchUnifiedBackend(query, new AbortController().signal);
    return songs.length ? songs : this.searchSongs(query, 20);
  }

  _decryptJioUrl(encUrl) {
    try {
      if (!encUrl || typeof CryptoJS === 'undefined') return '';
      const key = CryptoJS.enc.Utf8.parse('38346591');
      const dec = CryptoJS.DES.decrypt(
        { ciphertext: CryptoJS.enc.Base64.parse(encUrl) },
        key,
        { mode: CryptoJS.mode.ECB, padding: CryptoJS.pad.Pkcs7 }
      );
      let url = dec.toString(CryptoJS.enc.Utf8).trim();
      if (!url) return '';
      url = url.replace('_96.mp4', '_320.mp4').replace('_160.mp4', '_320.mp4');
      if (url.startsWith('http://')) url = 'https://' + url.slice(7);
      return url;
    } catch (e) {
      return '';
    }
  }

  async _fetchJioSaavnDirect(query, signal) {
    try {
      const sUrl = `https://www.jiosaavn.com/api.php?__call=search.getResults&_format=json&_marker=0&cc=in&includeMetaTags=1&q=${encodeURIComponent(query)}`;
      const r = await fetch(sUrl, { signal });
      if (!r.ok) return [];
      const data = await r.json();
      const raw = (data && Array.isArray(data.results)) ? data.results.slice(0, 8) : [];
      if (raw.length === 0) return [];
      const ids = raw.map(x => x.id).filter(Boolean).join(',');
      if (!ids) return [];
      const dUrl = `https://www.jiosaavn.com/api.php?__call=song.getDetails&cc=in&_marker=0%3F_marker%3D0&_format=json&pids=${ids}`;
      const r2 = await fetch(dUrl, { signal });
      if (!r2.ok) return [];
      const d2 = await r2.json();
      const out = [];
      for (const item of raw) {
        const det = (d2 && d2[item.id]) || item;
        if (isPodcastOrNonMusic(det)) continue;
        const enc = det.encrypted_media_url || '';
        const mediaUrl = this._decryptJioUrl(enc);
        if (!mediaUrl) continue;
        const formatted = this._formatJioSaavnSong({ ...det, media_url: mediaUrl });
        if (formatted) out.push(formatted);
      }
      return out;
    } catch (e) {
      return [];
    }
  }

  async _fetchJioSaavn(query, signal) {
    try {
      const resp = await fetch(`${PROVIDER_JIOSAAVN}/song/?query=${encodeURIComponent(query)}&songdata=true`, { signal });
      if (!resp.ok) return [];
      const data = await resp.json();
      if (!Array.isArray(data)) return [];
      return data.filter(item => !isPodcastOrNonMusic(item)).map(item => this._formatJioSaavnSong(item)).filter(Boolean);
    } catch (e) {
      return [];
    }
  }

  async _fetchGaana(query, signal) {
    try {
      const resp = await fetch(`${PROVIDER_GAANA}/songs/search?query=${encodeURIComponent(query)}`, { signal });
      if (!resp.ok) return [];
      const data = await resp.json();
      if (!Array.isArray(data)) return [];
      return data.filter(item => !isPodcastOrNonMusic(item)).map(item => this._formatGaanaSong(item)).filter(s => s && s.image && !s.image.includes('fallback_cover'));
    } catch (e) {
      return [];
    }
  }

  async _fetchMusicBrainz(query, signal) {
    try {
      const url = `${PROVIDER_MUSICBRAINZ}/recording/?query=${encodeURIComponent(query)}&fmt=json&limit=8`;
      const resp = await fetch(url, {
        headers: { 'User-Agent': 'VibeTunes/2.0 (ayantiks-vibetunes)' },
        signal
      });
      if (!resp.ok) return [];
      const data = await resp.json();
      const recs = data.recordings || [];
      return recs.map(r => this._formatMusicBrainzSong(r)).filter(Boolean);
    } catch (e) {
      return [];
    }
  }

  _formatMusicBrainzSong(rec) {
    const title = (rec.title || '').trim();
    if (!title) return null;
    const artist = (rec['artist-credit'] || []).map(ac => (ac.name || (ac.artist && ac.artist.name) || '') + (ac.joinphrase || '')).join('').trim() || 'Artist';
    const firstRel = (rec.releases && rec.releases[0]) || {};
    const album = firstRel.title || 'Single';
    const mbid = rec.id;
    const relMbid = firstRel.id;
    const cover = relMbid ? `https://coverartarchive.org/release/${relMbid}/front-500` : './static/fallback_cover.svg';

    return {
      id: `mb_${mbid}`,
      mbid: mbid,
      title: title,
      artist: artist,
      album: album,
      image: cover,
      media_url: '',
      duration: parseInt((rec.length || 0) / 1000),
      isHls: false,
      source: 'musicbrainz'
    };
  }

  // Instant Suggestions Autocomplete
  cancelSuggestions() {
    if (this.suggestionAbort) this.suggestionAbort.abort();
    this.suggestionAbort = null;
  }

  async getSuggestions(query) {
    if (!query || !query.trim()) return [];
    const q = query.trim();
    this.cancelSuggestions();
    this.suggestionAbort = new AbortController();
    const signal = this.suggestionAbort.signal;

    try {
      const backendUrl = `${VIBETUNES_BACKEND}/api/search/suggestions?q=${encodeURIComponent(q)}`;
      const backendResp = await fetch(backendUrl, { signal });
      if (backendResp.ok) {
        const backendData = await backendResp.json();
        const suggestions = backendData && Array.isArray(backendData.suggestions) ? backendData.suggestions : [];
        if (suggestions.length) return suggestions.filter(s => s && s.title).slice(0, 6).map(s => ({
          title: s.title,
          artist: s.artist || 'Artist',
          image: s.image || './static/fallback_cover.svg'
        }));
      }
    } catch (e) {
      // Keep autocomplete usable if the app backend is temporarily unavailable.
    }

    try {
      const url = `https://www.jiosaavn.com/api.php?__call=autocomplete.get&_format=json&_marker=0&cc=in&includeMetaTags=1&query=${encodeURIComponent(q)}`;
      const resp = await fetch(url, { signal });
      if (resp.ok) {
        const data = await resp.json();
        const rawSongs = (data && data.songs && Array.isArray(data.songs.data)) ? data.songs.data : [];
        return rawSongs.filter(s => !isPodcastOrNonMusic(s)).map(s => {
          let title = (s.title || '').replace(/&quot;/g, '"').replace(/&#039;/g, "'").replace(/&amp;/g, '&');
          title = title.replace(/\(From\s+[^)]+\)/gi, '').trim();
          let artist = s.more_info ? s.more_info.primary_artists : s.description;
          if (!artist) artist = 'Artist';
          artist = artist.replace(/&quot;/g, '"').replace(/&#039;/g, "'").replace(/&amp;/g, '&');
          const rawImg = s.image || '';
          const highResImg = rawImg ? rawImg.replace('50x50', '500x500').replace('150x150', '500x500') : './static/fallback_cover.svg';
          return {
            title: title,
            artist: artist,
            image: highResImg
          };
        });
      }
    } catch (e) {
      console.warn('Suggestions error:', e);
    }
    return [];
  }

  // LRCLIB Dynamic Synced Lyrics Service
  async getSyncedLyrics(title, artist, duration = 0) {
    const key = `${title.toLowerCase()}_${artist.toLowerCase()}`;
    if (CLIENT_LYRICS_CACHE.has(key)) {
      return CLIENT_LYRICS_CACHE.get(key);
    }

    const cleanTitle = title.replace(/\(From\s+[^)]+\)/gi, '').replace(/\[From\s+[^\]]+\]/gi, '').trim();
    const firstArtist = artist.split(',')[0].trim();

    try {
      // 1. Exact LRCLIB query
      let url = `${PROVIDER_LRCLIB}/get?track_name=${encodeURIComponent(cleanTitle)}&artist_name=${encodeURIComponent(firstArtist)}`;
      if (duration && parseInt(duration) > 0) {
        url += `&duration=${parseInt(duration)}`;
      }

      let resp = await fetch(url);
      if (resp.ok) {
        let data = await resp.json();
        if (data && data.syncedLyrics) {
          const parsed = this._parseLrc(data.syncedLyrics);
          if (parsed.length > 0) {
            const res = { synced: true, lines: parsed };
            CLIENT_LYRICS_CACHE.set(key, res);
            return res;
          }
        }
      }

      // 2. Search fallback on LRCLIB
      let searchUrl = `${PROVIDER_LRCLIB}/search?q=${encodeURIComponent(`${cleanTitle} ${firstArtist}`)}`;
      let sResp = await fetch(searchUrl);
      if (sResp.ok) {
        let sData = await sResp.json();
        if (Array.isArray(sData)) {
          for (let item of sData) {
            if (item.syncedLyrics) {
              const parsed = this._parseLrc(item.syncedLyrics);
              if (parsed.length > 0) {
                const res = { synced: true, lines: parsed };
                CLIENT_LYRICS_CACHE.set(key, res);
                return res;
              }
            }
          }
        }
      }
    } catch (e) {
      console.warn('LRCLIB fetch notice:', e);
    }

    // Fallback to unified backend synced lyrics endpoint
    try {
      const bUrl = `${VIBETUNES_BACKEND}/api/lyrics/synced?title=${encodeURIComponent(cleanTitle)}&artist=${encodeURIComponent(cleanArtist)}&duration=${encodeURIComponent(duration || 0)}`;
      const bResp = await fetch(bUrl);
      if (bResp.ok) {
        const bData = await bResp.json();
        if (bData && bData.synced && Array.isArray(bData.lines) && bData.lines.length > 0) {
          const res = { synced: true, lines: bData.lines };
          CLIENT_LYRICS_CACHE.set(key, res);
          return res;
        }
        if (bData && bData.plain) {
          const plainLines = String(bData.plain).split(/\r?\n/).map(l => l.trim()).filter(Boolean).map(t => ({ time: -1, text: t }));
          if (plainLines.length > 0) {
            const res = { synced: false, lines: plainLines };
            CLIENT_LYRICS_CACHE.set(key, res);
            return res;
          }
        }
      }
    } catch (e) {}

    return { synced: false, lines: [] };
  }

  _parseLrc(lrcText) {
    const lines = [];
    const re = /\[(\d{2}):(\d{2})\.(\d{2,3})\](.*)/;
    for (let rawLine of lrcText.split('\n')) {
      const match = rawLine.match(re);
      if (match) {
        const m = parseInt(match[1]);
        const s = parseInt(match[2]);
        const ms = parseFloat('0.' + match[3]);
        const timeSec = m * 60 + s + ms;
        const text = match[4].trim();
        if (text) {
          lines.push({ time: timeSec, text: text });
        }
      }
    }
    return lines.sort((a, b) => a.time - b.time);
  }

  _formatJioSaavnSong(item) {
    const rawImg = item.image || '';
    const img500 = rawImg ? rawImg.replace('150x150', '500x500').replace('50x50', '500x500') : './static/fallback_cover.svg';
    const dur = parseInt(item.duration || 0);

    let cleanTitle = (item.song || item.title || 'Untitled').replace(/&quot;/g, '"').replace(/&#039;/g, "'").replace(/&amp;/g, '&');
    cleanTitle = cleanTitle.replace(/\(From\s+[^)]+\)/gi, '').trim();

    let cleanArtist = (item.primary_artists || item.singers || 'Artist').replace(/&quot;/g, '"').replace(/&#039;/g, "'").replace(/&amp;/g, '&');

    return {
      id: item.id || `js_${Math.random()}`,
      title: cleanTitle,
      artist: cleanArtist,
      album: (item.album || 'Single').replace(/&quot;/g, '"').replace(/&#039;/g, "'").replace(/&amp;/g, '&'),
      image: img500,
      media_url: item.media_url || item.encrypted_media_url || '',
      duration: dur,
      play_count: parseInt(item.play_count || 0),
      isHls: false,
      source: 'jiosaavn'
    };
  }

  _formatGaanaSong(item) {
    let cover = '';
    if (item.images && item.images.urls) {
      cover = item.images.urls.large_artwork || item.images.urls.medium_artwork || item.images.urls.small_artwork || '';
    }

    let stream = '';
    let isHls = false;
    if (item.stream_urls && item.stream_urls.urls) {
      const urls = item.stream_urls.urls;
      stream = urls.very_high_quality || urls.high_quality || urls.medium_quality || urls.low_quality || '';
      if (stream.includes('.m3u8')) isHls = true;
    }

    let artistName = 'Artist';
    if (typeof item.artists === 'string') {
      artistName = item.artists;
    } else if (Array.isArray(item.artists) && item.artists.length > 0) {
      artistName = item.artists.map(a => typeof a === 'string' ? a : (a.name || '')).filter(Boolean).join(', ');
    }

    return {
      id: `gaana_${item.track_id || item.seokey}`,
      title: item.title || 'Untitled',
      artist: artistName,
      album: item.album || 'Single',
      image: cover || './static/fallback_cover.svg',
      media_url: stream,
      duration: parseInt(item.duration || 0),
      isHls: isHls,
      source: 'gaana'
    };
  }
}

window.vibetunesApi = new VibeTunesAPI();
