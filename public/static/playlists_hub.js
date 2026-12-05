/**
 * VibeTunes Unified Playlists Hub (Web + Android APK)
 * Renders BOTH:
 * - Made Playlists (user-created in VibeTunes)
 * - Imported Playlists (Spotify CSV + YouTube Music)
 */
(function (global) {
  'use strict';

  const WEB_CUSTOM_KEY = 'vibetunes_custom_playlists_v1';

  function esc(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function getMadePlaylists(isApk) {
    if (isApk && Array.isArray(global.userCustomPlaylists)) {
      return global.userCustomPlaylists.map(p => ({
        id: p.id,
        name: p.name || 'Untitled Playlist',
        cover: p.image || './static/fallback_cover.svg',
        tracks: Array.isArray(p.tracks) ? p.tracks : [],
        source: p.source && String(p.source).startsWith('spotify') ? 'spotify' : 'made'
      }));
    }
    try {
      const arr = JSON.parse(localStorage.getItem(WEB_CUSTOM_KEY) || '[]');
      return Array.isArray(arr) ? arr.map(p => ({
        id: p.id,
        name: p.name || 'Untitled Playlist',
        cover: p.cover || '/static/fallback_cover.svg',
        tracks: Array.isArray(p.tracks) ? p.tracks : [],
        source: 'made'
      })) : [];
    } catch (e) {
      return [];
    }
  }

  function getSpotifyImported(isApk) {
    try {
      const arr = JSON.parse(localStorage.getItem('vibetunes_imported_playlists_v1') || '[]');
      if (!Array.isArray(arr)) return [];
      // In APK, avoid duplicating items already pushed into userCustomPlaylists
      const madeIds = isApk && Array.isArray(global.userCustomPlaylists)
        ? new Set(global.userCustomPlaylists.map(p => p.id))
        : new Set();
      return arr.filter(p => !madeIds.has(p.id)).map(p => ({
        id: p.id,
        name: p.playlistName || 'Imported Spotify Playlist',
        cover: p.playlistCover || (isApk ? './static/fallback_cover.svg' : '/static/fallback_cover.svg'),
        tracks: Array.isArray(p.tracks) ? p.tracks : [],
        source: 'spotify',
        meta: `${p.matchedTracks || 0} matched`
      }));
    } catch (e) {
      return [];
    }
  }

  function getYoutubeImported(isApk) {
    try {
      const cache = JSON.parse(localStorage.getItem('vt_yt_music_cache_v1') || 'null');
      const list = (cache && Array.isArray(cache.importedPlaylists)) ? cache.importedPlaylists : [];
      return list.map(p => ({
        id: p.playlistId,
        name: p.title || 'YouTube Music Playlist',
        cover: p.thumbnail || (isApk ? './static/fallback_cover.svg' : '/static/fallback_cover.svg'),
        tracks: (p.tracks || []).filter(t => t.matchStatus === 'matched' && t.matchedTrack).map(t => t.matchedTrack),
        totalRaw: p.totalTracks || 0,
        source: 'youtube',
        meta: `${p.matchedTracks || 0}/${p.totalTracks || 0} matched`
      }));
    } catch (e) {
      return [];
    }
  }

  function playTracks(tracks) {
    if (!tracks || !tracks.length) return;
    if (typeof global.playTrackFromList === 'function') {
      global.playTrackFromList(tracks[0], tracks, 0);
    } else if (typeof global.playTrack === 'function') {
      global.playlistQueue = tracks;
      global.currentQueueIndex = 0;
      global.playTrack(tracks[0]);
    }
  }

  function createWebPlaylist() {
    const name = prompt('New playlist name:');
    if (!name || !name.trim()) return;
    const arr = getMadePlaylists(false);
    arr.unshift({
      id: 'vt_pl_' + Date.now(),
      name: name.trim(),
      cover: '/static/fallback_cover.svg',
      tracks: []
    });
    localStorage.setItem(WEB_CUSTOM_KEY, JSON.stringify(arr));
    render('#webPlaylistsHubHost', false);
  }

  function deletePlaylist(id, source, isApk) {
    if (source === 'spotify' && global.VibeTunesSpotifyImport) {
      global.VibeTunesSpotifyImport.remove(id);
      render(isApk ? '#apkPlaylistsHubHost' : '#webPlaylistsHubHost', isApk);
      return;
    }
    if (source === 'made') {
      if (!confirm('Delete this playlist?')) return;
      if (isApk && Array.isArray(global.userCustomPlaylists)) {
        global.userCustomPlaylists = global.userCustomPlaylists.filter(p => p.id !== id);
        if (typeof global.saveUserCustomPlaylists === 'function') global.saveUserCustomPlaylists();
        if (typeof global.renderAccountView === 'function') global.renderAccountView();
      } else {
        const next = getMadePlaylists(false).filter(p => p.id !== id);
        localStorage.setItem(WEB_CUSTOM_KEY, JSON.stringify(next));
      }
      render(isApk ? '#apkPlaylistsHubHost' : '#webPlaylistsHubHost', isApk);
    }
  }

  function openItem(id, source, isApk) {
    if (source === 'youtube' && global.VibeTunesYouTubeSync) {
      global.VibeTunesYouTubeSync.open({ isApk });
      global.VibeTunesYouTubeSync.openPlaylist(id);
      return;
    }
    if (isApk && source === 'made' && typeof global.openUserPlaylistDetail === 'function') {
      global.switchTab('account');
      setTimeout(() => global.openUserPlaylistDetail(id), 80);
      return;
    }
    const all = [...getMadePlaylists(isApk), ...getSpotifyImported(isApk)];
    const hit = all.find(p => p.id === id);
    if (hit && hit.tracks.length) {
      playTracks(hit.tracks);
    } else if (typeof global.showToast === 'function') {
      global.showToast('This playlist has no tracks yet.');
    }
  }

  function renderCards(items, isApk) {
    if (!items.length) return '';
    return items.map(pl => {
      const badge = pl.source === 'youtube'
        ? '<span style="padding:2px 7px;border-radius:999px;background:rgba(239,68,68,0.16);color:#fca5a5;font-size:0.66rem;font-weight:700;">YouTube Music</span>'
        : pl.source === 'spotify'
          ? '<span style="padding:2px 7px;border-radius:999px;background:rgba(30,215,96,0.15);color:#1ed760;font-size:0.66rem;font-weight:700;">Spotify</span>'
          : '<span style="padding:2px 7px;border-radius:999px;background:rgba(168,85,247,0.16);color:#e4e4e7;font-size:0.66rem;font-weight:700;">Made in VibeTunes</span>';
      const sub = pl.meta || `${pl.tracks.length} tracks`;
      return `
        <div style="background:#12131a;border:1px solid rgba(255,255,255,0.08);border-radius:14px;padding:12px;display:flex;align-items:center;gap:12px;">
          <img src="${esc(pl.cover)}" style="width:54px;height:54px;border-radius:10px;object-fit:cover;flex-shrink:0;" onerror="this.src='${isApk ? './static/fallback_cover.svg' : '/static/fallback_cover.svg'}';" />
          <div style="flex:1;min-width:0;cursor:pointer;" onclick="VibeTunesPlaylistsHub.open('${esc(pl.id)}','${esc(pl.source)}',${isApk})">
            <div style="font-size:0.9rem;font-weight:800;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(pl.name)}</div>
            <div style="display:flex;align-items:center;gap:6px;margin-top:4px;flex-wrap:wrap;">
              ${badge}
              <span style="font-size:0.72rem;color:#9ba1b0;">${esc(sub)}</span>
            </div>
          </div>
          ${pl.source !== 'youtube' ? `<button type="button" aria-label="Delete playlist" onclick="VibeTunesPlaylistsHub.remove('${esc(pl.id)}','${esc(pl.source)}',${isApk})" style="background:none;border:none;color:#fca5a5;font-size:1.1rem;cursor:pointer;padding:6px;">&times;</button>` : ''}
        </div>`;
    }).join('');
  }

  function render(selector, isApk) {
    const host = document.querySelector(selector);
    if (!host) return;
    const made = getMadePlaylists(isApk);
    const imported = [...getSpotifyImported(isApk), ...getYoutubeImported(isApk)];

    const newAction = isApk ? 'openCreatePlaylistModal()' : 'VibeTunesPlaylistsHub.createWeb()';
    host.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:16px;">
        <div>
          <h2 style="font-size:1.3rem;font-weight:800;margin:0;">Playlists</h2>
          <div style="font-size:0.78rem;color:#9ba1b0;margin-top:2px;">Made in VibeTunes &amp; Imported from Spotify / YouTube Music</div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <button type="button" onclick="${newAction}" style="padding:8px 14px;border-radius:999px;border:none;background:#272935;color:#f4f5f8;border:1px solid rgba(255,255,255,0.14);font-weight:800;font-size:0.78rem;cursor:pointer;">+ New Playlist</button>
          <button type="button" onclick="VibeTunesSpotifyImport.open({isApk:${!!isApk}})" style="padding:8px 14px;border-radius:999px;border:1px solid rgba(30,215,96,0.4);background:rgba(30,215,96,0.12);color:#1ed760;font-weight:700;font-size:0.78rem;cursor:pointer;">Import Spotify</button>
          <button type="button" onclick="VibeTunesYouTubeSync.open({isApk:${!!isApk}})" style="padding:8px 14px;border-radius:999px;border:1px solid rgba(239,68,68,0.4);background:rgba(239,68,68,0.12);color:#fca5a5;font-weight:700;font-size:0.78rem;cursor:pointer;">YouTube Music</button>
        </div>
      </div>

      <div style="font-size:0.86rem;font-weight:800;color:#e4e4e7;margin:10px 0 8px;">Made Playlists (${made.length})</div>
      ${made.length ? `<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px;margin-bottom:18px;">${renderCards(made, isApk)}</div>`
        : '<div style="padding:18px;border-radius:12px;background:#12131a;border:1px solid rgba(255,255,255,0.06);color:#9ba1b0;font-size:0.82rem;margin-bottom:18px;">No custom playlists yet. Tap <b>+ New Playlist</b> to create one.</div>'}

      <div style="font-size:0.86rem;font-weight:800;color:#e4e4e7;margin:10px 0 8px;">Imported Playlists (${imported.length})</div>
      ${imported.length ? `<div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:10px;">${renderCards(imported, isApk)}</div>`
        : '<div style="padding:18px;border-radius:12px;background:#12131a;border:1px solid rgba(255,255,255,0.06);color:#9ba1b0;font-size:0.82rem;">No imported playlists yet. Import from <b>Spotify CSV</b> or <b>YouTube Music</b> above.</div>'}
    `;
  }

  global.VibeTunesPlaylistsHub = {
    render,
    createWeb: createWebPlaylist,
    open: openItem,
    remove: deletePlaylist
  };
})(window);
