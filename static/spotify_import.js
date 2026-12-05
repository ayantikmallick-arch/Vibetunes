/**
 * VibeTunes Spotify Playlist Import (₹0 Implementation)
 * - Method A: CSV playlist import (drag-and-drop / file picker, RFC-4180 parser, preview & selection)
 * - Method B: Spotify playlist URL validation + official Spotify Embed + clear CSV guidance
 * - Matching Engine: Normalized title & artist matching against VibeTunes /song/ catalogue + manual override
 * - Persistence: Firebase Firestore (users/{userId}/playlists/{playlistId}) when available + localStorage
 */
(function (global) {
  'use strict';

  const STORAGE_KEY = 'vibetunes_imported_playlists_v1';
  const MAX_CSV_BYTES = 5 * 1024 * 1024; // 5 MB

  const state = {
    isApk: false,
    apiBase: '',
    rows: [],         // { id, title, artist, album, durationMs, selected, status, confidence, match, candidates }
    playlistName: 'Imported Spotify Playlist',
    playlistCover: '',
    spotifyPlaylistId: '',
    duplicatesSkipped: 0,
    matching: false,
    progressDone: 0,
    progressTotal: 0,
    manualSearchRowId: null
  };

  function getApiBase() {
    if (state.apiBase) return state.apiBase;
    if (location.protocol === 'file:' || state.isApk) return 'https://vibetunes-six.vercel.app';
    return '';
  }

  function esc(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function normalizeText(str) {
    return String(str || '')
      .toLowerCase()
      .replace(/\(feat\.[^)]*\)|\[feat\.[^\]]*\]/gi, ' ')
      .replace(/\(from\s+"[^"]*"\)|\(from\s+'[^']*'\)/gi, ' ')
      .replace(/\b(remastered|deluxe|radio edit|acoustic|live|version|lofi|lo-fi|slowed|reverb)\b/gi, ' ')
      .replace(/[^\p{L}\p{N}\s]/gu, ' ')
      .replace(/\s+/g, ' ')
      .trim();
  }

  function tokenOverlapScore(a, b) {
    const na = normalizeText(a);
    const nb = normalizeText(b);
    if (!na || !nb) return 0;
    if (na === nb) return 1;
    if (nb.includes(na) || na.includes(nb)) return 0.88;
    const ta = new Set(na.split(' ').filter(Boolean));
    const tb = new Set(nb.split(' ').filter(Boolean));
    let inter = 0;
    ta.forEach(t => { if (tb.has(t)) inter++; });
    return (2 * inter) / (ta.size + tb.size);
  }

  function scoreCandidate(srcTitle, srcArtist, cand) {
    const cTitle = cand.title || cand.song || '';
    const cArtist = cand.artist || cand.primary_artists || cand.singers || '';
    const tScore = tokenOverlapScore(srcTitle, cTitle);
    const aScore = srcArtist ? tokenOverlapScore(srcArtist, cArtist) : 0.7;
    const total = Math.round((tScore * 0.68 + aScore * 0.32) * 100);
    return Math.min(100, Math.max(0, total));
  }

  // RFC-4180 CSV parser
  function parseCsv(text) {
    const clean = text.replace(/^\uFEFF/, '');
    const rows = [];
    let row = [];
    let field = '';
    let inQuotes = false;

    for (let i = 0; i < clean.length; i++) {
      const ch = clean[i];
      if (inQuotes) {
        if (ch === '"') {
          if (clean[i + 1] === '"') {
            field += '"';
            i++;
          } else {
            inQuotes = false;
          }
        } else {
          field += ch;
        }
      } else {
        if (ch === '"') {
          inQuotes = true;
        } else if (ch === ',') {
          row.push(field.trim());
          field = '';
        } else if (ch === '\r') {
          if (clean[i + 1] === '\n') i++;
          row.push(field.trim());
          if (row.some(c => c !== '')) rows.push(row);
          row = [];
          field = '';
        } else if (ch === '\n') {
          row.push(field.trim());
          if (row.some(c => c !== '')) rows.push(row);
          row = [];
          field = '';
        } else {
          field += ch;
        }
      }
    }
    if (field.length > 0 || row.length > 0) {
      row.push(field.trim());
      if (row.some(c => c !== '')) rows.push(row);
    }
    return rows;
  }

  function findColumnIndex(headers, aliases) {
    const norm = headers.map(h => h.toLowerCase().replace(/[^a-z0-9]/g, ''));
    for (const a of aliases) {
      const idx = norm.indexOf(a.toLowerCase().replace(/[^a-z0-9]/g, ''));
      if (idx !== -1) return idx;
    }
    return -1;
  }

  function parseSpotifyCsv(csvText, fileName) {
    const grid = parseCsv(csvText);
    if (grid.length < 2) {
      throw new Error('CSV must contain a header row and at least one track.');
    }
    const headers = grid[0];
    const titleIdx = findColumnIndex(headers, ['Track Name', 'Title', 'Song', 'Name', 'Track']);
    const artistIdx = findColumnIndex(headers, ['Artist Name(s)', 'Artist Name', 'Artists', 'Artist', 'Primary Artist']);
    const albumIdx = findColumnIndex(headers, ['Album Name', 'Album']);
    const durIdx = findColumnIndex(headers, ['Duration (ms)', 'Duration', 'Track Duration (ms)']);

    if (titleIdx === -1) {
      throw new Error('Could not find a Track Name / Title column in this CSV.');
    }

    const seen = new Set();
    let duplicates = 0;
    const parsed = [];

    for (let r = 1; r < grid.length; r++) {
      const cols = grid[r];
      const title = (cols[titleIdx] || '').trim();
      if (!title) continue;
      const artist = artistIdx !== -1 ? (cols[artistIdx] || '').replace(/;/g, ', ').trim() : '';
      const album = albumIdx !== -1 ? (cols[albumIdx] || '').trim() : '';
      const durMs = durIdx !== -1 ? Number(cols[durIdx] || 0) : 0;

      const dedupKey = normalizeText(title) + '|' + normalizeText(artist);
      if (seen.has(dedupKey)) {
        duplicates++;
        continue;
      }
      seen.add(dedupKey);
      parsed.push({
        id: 'sp_' + r + '_' + Math.random().toString(36).slice(2, 7),
        title,
        artist,
        album,
        durationMs: isFinite(durMs) ? durMs : 0,
        selected: true,
        status: 'pending',
        confidence: 0,
        match: null,
        candidates: []
      });
    }

    if (parsed.length === 0) {
      throw new Error('No valid tracks were found in the uploaded CSV.');
    }

    state.rows = parsed;
    state.duplicatesSkipped = duplicates;
    state.playlistName = fileName
      ? fileName.replace(/\.csv$/i, '').replace(/[_-]+/g, ' ').trim() || 'Imported Spotify Playlist'
      : 'Imported Spotify Playlist';
  }

  function extractSpotifyPlaylistId(input) {
    const raw = String(input || '').trim();
    if (!raw) return '';
    const uriMatch = raw.match(/^spotify:playlist:([a-zA-Z0-9]{15,30})$/);
    if (uriMatch) return uriMatch[1];
    try {
      const u = new URL(raw);
      if (!u.hostname.includes('spotify.com')) return '';
      const m = u.pathname.match(/\/playlist\/([a-zA-Z0-9]{15,30})/);
      return m ? m[1] : '';
    } catch (e) {
      return '';
    }
  }

  async function searchCatalogue(query) {
    const url = `${getApiBase()}/song/?query=${encodeURIComponent(query)}&songdata=true&lyrics=false`;
    const res = await fetch(url);
    if (!res.ok) throw new Error('Catalogue search failed');
    const data = await res.json();
    if (Array.isArray(data)) return data;
    if (data && Array.isArray(data.results)) return data.results;
    if (data && Array.isArray(data.songs)) return data.songs;
    return [];
  }

  async function matchSelectedTracks() {
    const targets = state.rows.filter(r => r.selected);
    if (!targets.length) {
      showError('Select at least one track to match.');
      return;
    }
    state.matching = true;
    state.progressDone = 0;
    state.progressTotal = targets.length;
    renderModalBody();

    // Fast <500ms parallel server batch match (YT Music API metadata + catalogue + AI fallback)
    try {
      const res = await fetch(`${getApiBase()}/api/integrations/youtube/match-batch`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          tracks: targets.map(r => ({ title: r.title, artist: r.artist, isrc: r.isrc || '' }))
        })
      });
      if (res.ok) {
        const data = await res.json();
        if (data && data.status && Array.isArray(data.results)) {
          data.results.forEach((m, i) => {
            const row = targets[i];
            if (!row) return;
            row.match = m.matchedTrack || null;
            row.confidence = m.confidence || 0;
            row.status = m.matchedTrack ? 'matched' : 'unmatched';
          });
          state.progressDone = targets.length;
          state.matching = false;
          const firstWithImg = state.rows.find(r => r.match && r.match.image);
          if (firstWithImg && !state.playlistCover) state.playlistCover = firstWithImg.match.image;
          renderModalBody();
          return;
        }
      }
    } catch (e) {}

    const concurrency = 6;
    let cursor = 0;

    async function worker() {
      while (cursor < targets.length) {
        const idx = cursor++;
        const row = targets[idx];
        try {
          const q = `${row.title} ${row.artist}`.trim();
          const cands = await searchCatalogue(q);
          row.candidates = cands.slice(0, 6);
          let best = null;
          let bestScore = 0;
          for (const c of row.candidates) {
            const sc = scoreCandidate(row.title, row.artist, c);
            if (sc > bestScore) {
              bestScore = sc;
              best = c;
            }
          }
          if (best && bestScore >= 52) {
            row.match = best;
            row.confidence = bestScore;
            row.status = 'matched';
          } else {
            row.match = null;
            row.confidence = bestScore;
            row.status = 'unmatched';
          }
        } catch (e) {
          row.match = null;
          row.confidence = 0;
          row.status = 'unmatched';
        }
        state.progressDone++;
        updateProgressUI();
      }
    }

    await Promise.all(Array.from({ length: Math.min(concurrency, targets.length) }, worker));
    state.matching = false;

    const firstWithImg = state.rows.find(r => r.match && r.match.image);
    if (firstWithImg && !state.playlistCover) {
      state.playlistCover = firstWithImg.match.image;
    }
    renderModalBody();
  }

  function updateProgressUI() {
    const bar = document.getElementById('vtSpProgFill');
    const lbl = document.getElementById('vtSpProgLabel');
    if (bar && state.progressTotal > 0) {
      bar.style.width = `${Math.round((state.progressDone / state.progressTotal) * 100)}%`;
    }
    if (lbl) {
      lbl.textContent = `Matching ${state.progressDone} / ${state.progressTotal} tracks against VibeTunes catalogue...`;
    }
  }

  function getImportedPlaylists() {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]');
    } catch (e) {
      return [];
    }
  }

  function saveImportedPlaylistsLocal(list) {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(list));
  }

  async function saveToAccount() {
    const matchedRows = state.rows.filter(r => r.selected && r.status === 'matched' && r.match);
    const unmatchedRows = state.rows.filter(r => r.selected && r.status !== 'matched');
    if (!matchedRows.length) {
      showError('No matched tracks to save. Use "Find Match" on unmatched tracks first.');
      return;
    }

    const nameInput = document.getElementById('vtSpPlaylistName');
    const plName = (nameInput ? nameInput.value : state.playlistName).trim() || 'Imported Spotify Playlist';
    const existing = getImportedPlaylists();

    if (existing.some(p => p.playlistName.toLowerCase() === plName.toLowerCase())) {
      if (!confirm(`A playlist named "${plName}" was already imported. Save another copy?`)) return;
    }

    const playlistId = 'sp_' + Date.now();
    const tracks = matchedRows.map(r => Object.assign({}, r.match, {
      importedFromTitle: r.title,
      importedFromArtist: r.artist,
      matchConfidence: r.confidence
    }));

    const record = {
      id: playlistId,
      playlistName: plName,
      playlistCover: state.playlistCover || (tracks[0] && tracks[0].image) || './static/fallback_cover.svg',
      source: state.spotifyPlaylistId ? `spotify:${state.spotifyPlaylistId}` : 'spotify_csv',
      importedAt: new Date().toISOString(),
      totalTracks: state.rows.filter(r => r.selected).length,
      matchedTracks: matchedRows.length,
      unmatchedTracks: unmatchedRows.length,
      tracks
    };

    // 1. Save to local imported list
    existing.unshift(record);
    saveImportedPlaylistsLocal(existing);

    // 2. Sync to APK custom playlists if running in APK
    if (typeof global.userCustomPlaylists !== 'undefined' && Array.isArray(global.userCustomPlaylists)) {
      global.userCustomPlaylists.unshift({
        id: playlistId,
        name: plName,
        image: record.playlistCover,
        source: record.source,
        tracks
      });
      if (typeof global.saveUserCustomPlaylists === 'function') global.saveUserCustomPlaylists();
      if (typeof global.renderAccountView === 'function') global.renderAccountView();
    }

    // 3. Save to Firebase Firestore users/{userId}/playlists/{playlistId} if authenticated & Firestore loaded
    try {
      if (global.firebase && firebase.apps && firebase.apps.length && typeof firebase.firestore === 'function') {
        const user = firebase.auth && firebase.auth().currentUser;
        if (user && user.uid) {
          await firebase.firestore()
            .collection('users').doc(user.uid)
            .collection('playlists').doc(playlistId)
            .set(record);
        }
      }
    } catch (e) {
      console.warn('Firestore playlist sync skipped:', e.message);
    }

    renderSuccessScreen(record);
    renderWebImportedPlaylistsSection();
  }

  async function deleteImportedPlaylist(playlistId) {
    if (!confirm('Delete this imported playlist?')) return;
    const next = getImportedPlaylists().filter(p => p.id !== playlistId);
    saveImportedPlaylistsLocal(next);

    if (typeof global.userCustomPlaylists !== 'undefined' && Array.isArray(global.userCustomPlaylists)) {
      global.userCustomPlaylists = global.userCustomPlaylists.filter(p => p.id !== playlistId);
      if (typeof global.saveUserCustomPlaylists === 'function') global.saveUserCustomPlaylists();
      if (typeof global.renderAccountView === 'function') global.renderAccountView();
    }

    try {
      if (global.firebase && firebase.apps && firebase.apps.length && typeof firebase.firestore === 'function') {
        const user = firebase.auth && firebase.auth().currentUser;
        if (user && user.uid) {
          await firebase.firestore().collection('users').doc(user.uid).collection('playlists').doc(playlistId).delete();
        }
      }
    } catch (e) {}

    renderWebImportedPlaylistsSection();
  }

  function playImportedPlaylist(playlistId) {
    const pl = getImportedPlaylists().find(p => p.id === playlistId);
    if (!pl || !pl.tracks || !pl.tracks.length) return;
    if (typeof global.playTrackFromList === 'function') {
      global.playTrackFromList(pl.tracks[0], pl.tracks, 0);
    } else if (typeof global.playTrack === 'function') {
      global.playlistQueue = pl.tracks;
      global.currentQueueIndex = 0;
      global.playTrack(pl.tracks[0]);
    }
  }

  function renderWebImportedPlaylistsSection() {
    const host = document.getElementById('vtImportedPlaylistsHost');
    if (!host) return;
    const list = getImportedPlaylists();
    if (!list.length) {
      host.innerHTML = '';
      host.style.display = 'none';
      return;
    }
    host.style.display = 'block';
    host.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;margin:18px 0 10px;">
        <div style="font-size:1.05rem;font-weight:800;color:#fff;">Imported Spotify Playlists</div>
        <button type="button" onclick="VibeTunesSpotifyImport.open()" style="background:#1ed760;color:#090a0d;border:none;border-radius:999px;padding:6px 12px;font-size:0.75rem;font-weight:800;cursor:pointer;">+ Import CSV</button>
      </div>
      <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:12px;">
        ${list.map(pl => `
          <div style="background:#12131a;border:1px solid rgba(255,255,255,0.08);border-radius:14px;padding:12px;display:flex;gap:10px;align-items:center;">
            <img src="${esc(pl.playlistCover || './static/fallback_cover.svg')}" style="width:52px;height:52px;border-radius:10px;object-fit:cover;flex-shrink:0;" onerror="this.src='./static/fallback_cover.svg';" />
            <div style="flex:1;min-width:0;cursor:pointer;" onclick="VibeTunesSpotifyImport.play('${esc(pl.id)}')">
              <div style="font-size:0.88rem;font-weight:700;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(pl.playlistName)}</div>
              <div style="font-size:0.72rem;color:#9ba1b0;margin-top:2px;">${pl.matchedTracks} matched &bull; ${pl.unmatchedTracks} unmatched</div>
            </div>
            <button type="button" aria-label="Delete playlist" onclick="VibeTunesSpotifyImport.remove('${esc(pl.id)}')" style="background:none;border:none;color:#fca5a5;cursor:pointer;padding:6px;font-size:1rem;">&times;</button>
          </div>
        `).join('')}
      </div>`;
  }

  function showError(msg) {
    const el = document.getElementById('vtSpErrorBox');
    if (el) {
      el.textContent = msg;
      el.style.display = 'block';
    }
  }

  function clearError() {
    const el = document.getElementById('vtSpErrorBox');
    if (el) el.style.display = 'none';
  }

  function ensureModalExists() {
    if (document.getElementById('vtSpotifyImportModal')) return;
    const modal = document.createElement('div');
    modal.id = 'vtSpotifyImportModal';
    modal.style.cssText = 'position:fixed;inset:0;background:rgba(5,6,10,0.82);backdrop-filter:blur(8px);z-index:500;display:none;align-items:center;justify-content:center;padding:14px;';
    modal.innerHTML = `
      <div style="width:100%;max-width:740px;max-height:88vh;overflow-y:auto;background:#12131a;border:1px solid rgba(255,255,255,0.1);border-radius:20px;padding:20px;color:#f4f5f8;box-shadow:0 24px 60px rgba(0,0,0,0.75);" onclick="event.stopPropagation()">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:14px;">
          <div style="display:flex;align-items:center;gap:10px;">
            <span style="width:34px;height:34px;border-radius:10px;background:rgba(30,215,96,0.15);color:#1ed760;display:inline-flex;align-items:center;justify-content:center;font-weight:800;">S</span>
            <div>
              <div style="font-size:1.08rem;font-weight:800;">Import Spotify Playlist (&#8377;0 Free)</div>
              <div style="font-size:0.74rem;color:#9ba1b0;">CSV tracklist import + VibeTunes catalogue matching</div>
            </div>
          </div>
          <button type="button" onclick="VibeTunesSpotifyImport.close()" style="width:34px;height:34px;border-radius:50%;border:1px solid rgba(255,255,255,0.12);background:#1b1d28;color:#fff;font-size:1.1rem;cursor:pointer;">&times;</button>
        </div>
        <div id="vtSpErrorBox" style="display:none;margin-bottom:12px;padding:10px 12px;border-radius:10px;background:rgba(239,68,68,0.14);border:1px solid rgba(239,68,68,0.35);color:#fca5a5;font-size:0.82rem;"></div>
        <div id="vtSpModalBody"></div>
      </div>`;
    modal.addEventListener('click', (e) => { if (e.target === modal) closeModal(); });
    document.body.appendChild(modal);
  }

  function handleFile(file) {
    clearError();
    if (!file) return;
    if (!/\.csv$/i.test(file.name) && file.type !== 'text/csv' && file.type !== 'application/vnd.ms-excel') {
      showError('Please upload a valid .csv file.');
      return;
    }
    if (file.size > MAX_CSV_BYTES) {
      showError('CSV file exceeds 5 MB limit.');
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      try {
        parseSpotifyCsv(String(reader.result || ''), file.name);
        renderModalBody();
      } catch (err) {
        showError(err.message || 'Could not parse CSV.');
      }
    };
    reader.readAsText(file);
  }

  function renderModalBody() {
    const body = document.getElementById('vtSpModalBody');
    if (!body) return;

    const matchedCount = state.rows.filter(r => r.status === 'matched').length;
    const unmatchedCount = state.rows.filter(r => r.status === 'unmatched').length;
    const hasMatchedPass = state.rows.some(r => r.status === 'matched' || r.status === 'unmatched');

    body.innerHTML = `
      <!-- Method B: Spotify URL + Official Embed -->
      <div style="background:#0d0e14;border:1px solid rgba(255,255,255,0.08);border-radius:14px;padding:14px;margin-bottom:14px;">
        <div style="font-size:0.82rem;font-weight:700;margin-bottom:6px;">Option 1: Preview Spotify Playlist URL</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <input id="vtSpUrlInput" type="url" value="${esc(state.spotifyPlaylistId ? 'https://open.spotify.com/playlist/' + state.spotifyPlaylistId : '')}" placeholder="https://open.spotify.com/playlist/..." style="flex:1;min-width:200px;padding:9px 12px;border-radius:10px;background:#151722;border:1px solid rgba(255,255,255,0.12);color:#fff;font-size:0.84rem;" />
          <button type="button" onclick="VibeTunesSpotifyImport.loadUrl()" style="padding:9px 14px;border-radius:10px;border:1px solid rgba(30,215,96,0.4);background:rgba(30,215,96,0.14);color:#1ed760;font-weight:700;font-size:0.82rem;cursor:pointer;">Preview URL</button>
        </div>
        <div style="font-size:0.74rem;color:#9ba1b0;margin-top:7px;line-height:1.45;">
          Note: A playlist URL alone cannot export full tracklists without restricted/paid APIs. Export your playlist as a free CSV (e.g., via <b>Exportify</b>) and upload it below.
        </div>
        ${state.spotifyPlaylistId ? `<iframe style="margin-top:10px;border-radius:12px;border:none;width:100%;height:152px;" src="https://open.spotify.com/embed/playlist/${esc(state.spotifyPlaylistId)}?utm_source=generator&theme=0" allow="autoplay; clipboard-write; encrypted-media; fullscreen; picture-in-picture" loading="lazy"></iframe>` : ''}
      </div>

      <!-- Method A: CSV Drag & Drop Upload -->
      <div id="vtSpDropZone" style="border:1.5px dashed rgba(168,85,247,0.45);border-radius:14px;padding:18px;text-align:center;background:rgba(168,85,247,0.06);cursor:pointer;margin-bottom:14px;" onclick="document.getElementById('vtSpCsvInput').click()">
        <input id="vtSpCsvInput" type="file" accept=".csv,text/csv" style="display:none;" onchange="VibeTunesSpotifyImport.onFile(this.files[0])" />
        <div style="font-size:0.9rem;font-weight:700;">Option 2: Drop Spotify CSV here or tap to browse</div>
        <div style="font-size:0.74rem;color:#9ba1b0;margin-top:4px;">Supports Exportify / standard CSV (Track Name, Artist Name(s), Album Name)</div>
      </div>

      ${state.matching ? `
        <div style="margin-bottom:14px;">
          <div id="vtSpProgLabel" style="font-size:0.8rem;color:#e4e4e7;margin-bottom:6px;">Matching ${state.progressDone} / ${state.progressTotal} tracks...</div>
          <div style="height:6px;border-radius:999px;background:#1e202c;overflow:hidden;">
            <div id="vtSpProgFill" style="height:100%;width:0%;background:#1ed760;transition:width 0.15s ease-out;"></div>
          </div>
        </div>
      ` : ''}

      ${state.rows.length ? `
        <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:10px;">
          <input id="vtSpPlaylistName" value="${esc(state.playlistName)}" placeholder="Playlist name" style="flex:1;min-width:180px;padding:9px 12px;border-radius:10px;background:#0d0e14;border:1px solid rgba(255,255,255,0.12);color:#fff;font-size:0.86rem;font-weight:700;" />
          <button type="button" onclick="VibeTunesSpotifyImport.matchAll()" style="padding:9px 14px;border-radius:10px;border:none;background:#272935;color:#f4f5f8;border:1px solid rgba(255,255,255,0.14);font-weight:800;font-size:0.82rem;cursor:pointer;">Match in VibeTunes</button>
          ${hasMatchedPass ? `<button type="button" onclick="VibeTunesSpotifyImport.save()" style="padding:9px 14px;border-radius:10px;border:none;background:#1ed760;color:#090a0d;font-weight:800;font-size:0.82rem;cursor:pointer;">Save (${matchedCount})</button>` : ''}
        </div>
        <div style="font-size:0.74rem;color:#9ba1b0;margin-bottom:8px;">
          ${state.rows.length} tracks loaded${state.duplicatesSkipped ? ` (${state.duplicatesSkipped} duplicates skipped)` : ''}${hasMatchedPass ? ` &bull; <span style="color:#1ed760;">${matchedCount} matched</span> &bull; <span style="color:#fca5a5;">${unmatchedCount} unmatched</span>` : ''}
        </div>
        <div style="max-height:280px;overflow-y:auto;border:1px solid rgba(255,255,255,0.08);border-radius:12px;">
          ${state.rows.map(r => `
            <div style="display:flex;align-items:center;gap:10px;padding:9px 12px;border-bottom:1px solid rgba(255,255,255,0.05);font-size:0.8rem;">
              <input type="checkbox" ${r.selected ? 'checked' : ''} onchange="VibeTunesSpotifyImport.toggleRow('${esc(r.id)}', this.checked)" />
              <div style="flex:1;min-width:0;">
                <div style="font-weight:700;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(r.title)}</div>
                <div style="font-size:0.72rem;color:#9ba1b0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(r.artist || 'Unknown artist')}${r.album ? ' &bull; ' + esc(r.album) : ''}</div>
              </div>
              ${r.status === 'matched' ? `<span style="padding:3px 8px;border-radius:999px;background:rgba(30,215,96,0.15);color:#1ed760;font-size:0.7rem;font-weight:700;">${r.confidence}%</span>` : ''}
              ${r.status === 'unmatched' ? `<span style="padding:3px 8px;border-radius:999px;background:rgba(239,68,68,0.14);color:#fca5a5;font-size:0.7rem;font-weight:700;">Unmatched</span>` : ''}
              <button type="button" onclick="VibeTunesSpotifyImport.openManual('${esc(r.id)}')" style="padding:4px 8px;border-radius:8px;border:1px solid rgba(255,255,255,0.12);background:#1b1d28;color:#d4d4d8;font-size:0.7rem;cursor:pointer;">Find Match</button>
            </div>
          `).join('')}
        </div>
      ` : ''}
    `;

    const dz = document.getElementById('vtSpDropZone');
    if (dz) {
      dz.addEventListener('dragover', (e) => { e.preventDefault(); dz.style.borderColor = '#1ed760'; });
      dz.addEventListener('dragleave', () => { dz.style.borderColor = 'rgba(168,85,247,0.45)'; });
      dz.addEventListener('drop', (e) => {
        e.preventDefault();
        dz.style.borderColor = 'rgba(168,85,247,0.45)';
        if (e.dataTransfer && e.dataTransfer.files[0]) handleFile(e.dataTransfer.files[0]);
      });
    }
  }

  function renderSuccessScreen(record) {
    const body = document.getElementById('vtSpModalBody');
    if (!body) return;
    body.innerHTML = `
      <div style="text-align:center;padding:24px 12px;">
        <img src="${esc(record.playlistCover)}" style="width:86px;height:86px;border-radius:14px;object-fit:cover;margin-bottom:12px;" onerror="this.src='./static/fallback_cover.svg';" />
        <div style="font-size:1.15rem;font-weight:800;color:#1ed760;">Playlist Imported!</div>
        <div style="font-size:0.9rem;color:#fff;margin-top:4px;font-weight:700;">${esc(record.playlistName)}</div>
        <div style="font-size:0.78rem;color:#9ba1b0;margin-top:4px;">${record.matchedTracks} of ${record.totalTracks} tracks matched and saved to your account.</div>
        <div style="display:flex;gap:10px;justify-content:center;margin-top:16px;">
          <button type="button" onclick="VibeTunesSpotifyImport.play('${esc(record.id)}');VibeTunesSpotifyImport.close();" style="padding:10px 18px;border-radius:999px;border:none;background:#1ed760;color:#090a0d;font-weight:800;cursor:pointer;">Play Playlist</button>
          <button type="button" onclick="VibeTunesSpotifyImport.close()" style="padding:10px 18px;border-radius:999px;border:1px solid rgba(255,255,255,0.14);background:#1b1d28;color:#fff;font-weight:700;cursor:pointer;">Done</button>
        </div>
      </div>`;
  }

  async function openManualMatch(rowId) {
    const row = state.rows.find(r => r.id === rowId);
    if (!row) return;
    const q = prompt(`Search VibeTunes catalogue for "${row.title}":`, `${row.title} ${row.artist}`.trim());
    if (!q) return;
    try {
      const cands = await searchCatalogue(q);
      if (!cands.length) { showError('No results found for that query.'); return; }
      row.match = cands[0];
      row.confidence = scoreCandidate(row.title, row.artist, cands[0]);
      row.status = 'matched';
      clearError();
      renderModalBody();
    } catch (e) {
      showError('Manual search failed.');
    }
  }

  function openModal(opts) {
    if (opts && opts.isApk) state.isApk = true;
    ensureModalExists();
    clearError();
    renderModalBody();
    document.getElementById('vtSpotifyImportModal').style.display = 'flex';
  }

  function closeModal() {
    const m = document.getElementById('vtSpotifyImportModal');
    if (m) m.style.display = 'none';
  }

  global.VibeTunesSpotifyImport = {
    open: openModal,
    close: closeModal,
    onFile: handleFile,
    loadUrl: function () {
      clearError();
      const inp = document.getElementById('vtSpUrlInput');
      const id = extractSpotifyPlaylistId(inp ? inp.value : '');
      if (!id) { showError('Enter a valid Spotify playlist URL (open.spotify.com/playlist/...).'); return; }
      state.spotifyPlaylistId = id;
      renderModalBody();
    },
    toggleRow: function (id, checked) {
      const r = state.rows.find(x => x.id === id);
      if (r) r.selected = !!checked;
    },
    matchAll: matchSelectedTracks,
    save: saveToAccount,
    openManual: openManualMatch,
    play: playImportedPlaylist,
    remove: deleteImportedPlaylist,
    renderWebHost: renderWebImportedPlaylistsSection
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', renderWebImportedPlaylistsSection);
  } else {
    renderWebImportedPlaylistsSection();
  }
})(window);
