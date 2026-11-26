// VibeTunes Mobile & Web Universal API Client
// Connects directly to multi-provider streaming sources:
// 1. JioSaavn Cloud Provider: https://jio-saavn-api-alpha.vercel.app/
// 2. Gaana Cloud Provider: https://gaana-py-six.vercel.app/
// 3. Direct JioSaavn Autocomplete & Metadata Service

const PROVIDER_JIOSAAVN = 'https://jio-saavn-api-alpha.vercel.app';
const PROVIDER_GAANA = 'https://gaana-py-six.vercel.app';

// Comprehensive filter list to eliminate podcasts, talks, sermons, and non-music audio
const NON_MUSIC_KEYWORDS = [
  'podcast', 'shadowing', 'lesson', 'episode', 'audiobook',
  'meditation', 'spoken', 'lecture', 'satsang', 'katha',
  'motivation', 'church of nebula', 'spacewoman', 'hypnosis',
  'sound effect', 'white noise', 'sleep sound', 'binaural',
  'english shadowing', 'study with me', 'ambient noise',
  'affirmation', 'guided sleep', 'asmr', 'frequency 432',
  'b1', 'b2', 'c1', 'intermediate english', 'flute redone',
  'summer session', 'yoga music', 'relaxation ambient'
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
  }

  // Unified search across JioSaavn & Gaana
  async searchSongs(query, limit = 20) {
    if (!query || !query.trim()) return [];
    const trimmed = query.trim();
    const mapped = CATEGORY_QUERY_MAP[trimmed.toLowerCase()] || trimmed;

    if (this.currentAbort) {
      this.currentAbort.abort();
    }
    this.currentAbort = new AbortController();
    const signal = this.currentAbort.signal;

    let songs = [];
    let seenTitles = new Set();

    // 1. Query JioSaavn Cloud Provider
    try {
      const resp = await fetch(`${PROVIDER_JIOSAAVN}/song/?query=${encodeURIComponent(mapped)}&songdata=true`, { signal });
      if (resp.ok) {
        const data = await resp.json();
        if (Array.isArray(data)) {
          data.forEach(item => {
            if (isPodcastOrNonMusic(item)) return;
            const cleanTitle = (item.song || item.title || '').trim();
            if (cleanTitle && !seenTitles.has(cleanTitle.toLowerCase())) {
              seenTitles.add(cleanTitle.toLowerCase());
              const formatted = this._formatJioSaavnSong(item);
              if (formatted) songs.push(formatted);
            }
          });
        }
      }
    } catch (e) {
      if (e.name === 'AbortError') throw e;
      console.warn('JioSaavn provider query notice:', e);
    }

    // 2. Query Gaana Cloud Provider if fewer than 6 songs found
    if (songs.length < 6) {
      try {
        const resp2 = await fetch(`${PROVIDER_GAANA}/songs/search?query=${encodeURIComponent(mapped)}`, { signal });
        if (resp2.ok) {
          const gaanaData = await resp2.json();
          if (Array.isArray(gaanaData)) {
            gaanaData.forEach(item => {
              if (isPodcastOrNonMusic(item)) return;
              const cleanTitle = (item.title || '').trim();
              if (cleanTitle && !seenTitles.has(cleanTitle.toLowerCase())) {
                const formatted = this._formatGaanaSong(item);
                // Only include Gaana track if it has a genuine artwork URL
                if (formatted && formatted.image && !formatted.image.includes('fallback_cover')) {
                  seenTitles.add(cleanTitle.toLowerCase());
                  songs.push(formatted);
                }
              }
            });
          }
        }
      } catch (ge) {
        if (ge.name === 'AbortError') throw ge;
        console.warn('Gaana provider query notice:', ge);
      }
    }

    return songs.slice(0, limit);
  }

  // Instant Suggestions Autocomplete
  async getSuggestions(query) {
    if (!query || !query.trim()) return [];
    const q = query.trim();

    try {
      const url = `https://www.jiosaavn.com/api.php?__call=autocomplete.get&_format=json&_marker=0&cc=in&includeMetaTags=1&query=${encodeURIComponent(q)}`;
      const resp = await fetch(url);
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

  // Format JioSaavn track into standard model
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
      isHls: false,
      source: 'jiosaavn'
    };
  }

  // Format Gaana track into standard model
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
