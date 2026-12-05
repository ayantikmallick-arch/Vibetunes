/**
 * VibeTunes YouTube Music Playlist Integration (Web + Android)
 * Uses official YouTube Data API v3 via authenticated backend (/api/integrations/youtube/*)
 * - Web: system OAuth redirect
 * - Android: secure system browser via AndroidBridge.openExternalUrl + vibetunes://auth deep link
 */
(function (global) {
  'use strict';

  const LOCAL_CACHE_KEY = 'vt_yt_music_cache_v1';
  const state = {
    isApk: location.protocol === 'file:',
    authState: 'loading', // 'loading' | 'authenticated' | 'unauthenticated'
    firebaseUser: null,
    status: null,
    discovered: [],
    selectedIds: new Set(),
    importing: false,
    syncing: false,
    activePlaylistId: null,
    screen: 'status' // 'status' | 'discover' | 'playlist'
  };

  function apiBase() {
    return (location.protocol === 'file:' || state.isApk) ? 'https://vibetunes-six.vercel.app' : '';
  }

  function esc(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  async function waitForFirebaseUser() {
    if (global.__vtFirebaseAuthReady) {
      try { await global.__vtFirebaseAuthReady; } catch (e) {}
    }
    const deadline = Date.now() + 4500;
    while ((!global.firebase || !firebase.apps || !firebase.apps.length || typeof firebase.auth !== 'function') && Date.now() < deadline) {
      await new Promise(r => setTimeout(r, 80));
    }
    if (!global.firebase || !firebase.apps || !firebase.apps.length || typeof firebase.auth !== 'function') {
      return null;
    }
    const auth = firebase.auth();
    if (auth.currentUser) return auth.currentUser;
    return await new Promise((resolve) => {
      let settled = false;
      const timer = setTimeout(() => {
        if (!settled) { settled = true; try { unsub(); } catch (e) {} resolve(auth.currentUser || null); }
      }, 3000);
      const unsub = auth.onAuthStateChanged((user) => {
        if (!settled) {
          settled = true;
          clearTimeout(timer);
          try { unsub(); } catch (e) {}
          resolve(user || null);
        }
      });
    });
  }

  async function getFirebaseIdToken() {
    const user = await waitForFirebaseUser();
    state.firebaseUser = user;
    state.authState = user ? 'authenticated' : 'unauthenticated';
    if (!user) return '';
    try {
      return await user.getIdToken();
    } catch (e) {
      return '';
    }
  }

  async function apiFetch(path, opts) {
    const token = await getFirebaseIdToken();
    if (!token) {
      throw new Error('Please sign in with your VibeTunes account first.');
    }
    const headers = Object.assign({ 'Authorization': `Bearer ${token}` }, (opts && opts.headers) || {});
    const res = await fetch(`${apiBase()}${path}`, Object.assign({}, opts, { headers }));
    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.status === false) {
      throw new Error(data.error || `Request failed (${res.status})`);
    }
    return data;
  }

  function cacheLocal(data) {
    try { localStorage.setItem(LOCAL_CACHE_KEY, JSON.stringify(data)); } catch (e) {}
  }

  function loadLocalCache() {
    try { return JSON.parse(localStorage.getItem(LOCAL_CACHE_KEY) || 'null'); } catch (e) { return null; }
  }

  async function mirrorToFirestore(statusData) {
    try {
      if (!global.firebase || !firebase.apps || !firebase.apps.length || typeof firebase.firestore !== 'function') return;
      const user = firebase.auth && firebase.auth().currentUser;
      if (!user || !user.uid) return;
      const db = firebase.firestore();
      const userRef = db.collection('users').doc(user.uid);
      await userRef.collection('integrations').doc('youtubeMusic').set({
        connectionStatus: statusData.connectionStatus || 'disconnected',
        accountName: statusData.accountName || '',
        accountEmail: statusData.accountEmail || '',
        grantedScopes: statusData.grantedScopes || [],
        lastSyncedAt: statusData.lastSyncedAt || null,
        autoSyncEnabled: !!statusData.autoSyncEnabled,
        autoSyncHours: statusData.autoSyncHours || 6
      }, { merge: true });

      const pls = statusData.importedPlaylists || [];
      for (const pl of pls) {
        const plRef = userRef.collection('importedPlaylists').doc(pl.playlistId);
        await plRef.set({
          sourcePlaylistId: pl.sourcePlaylistId,
          source: 'youtube_music',
          title: pl.title,
          thumbnail: pl.thumbnail || '',
          totalTracks: pl.totalTracks || 0,
          matchedTracks: pl.matchedTracks || 0,
          unmatchedTracks: pl.unmatchedTracks || 0,
          importStatus: pl.importStatus || 'imported',
          lastSyncedAt: pl.lastSyncedAt || null
        }, { merge: true });
      }
    } catch (e) {}
  }

  function ensureModal() {
    if (document.getElementById('vtYtMusicModal')) return;
    const el = document.createElement('div');
    el.id = 'vtYtMusicModal';
    el.style.cssText = 'position:fixed;inset:0;background:rgba(5,6,10,0.84);backdrop-filter:blur(8px);z-index:520;display:none;align-items:center;justify-content:center;padding:14px;';
    el.innerHTML = `
      <div style="width:100%;max-width:720px;max-height:88vh;overflow-y:auto;background:#12131a;border:1px solid rgba(255,255,255,0.1);border-radius:20px;padding:20px;color:#f4f5f8;box-shadow:0 24px 60px rgba(0,0,0,0.75);" onclick="event.stopPropagation()">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:14px;">
          <div style="display:flex;align-items:center;gap:10px;">
            <span style="width:36px;height:36px;border-radius:50%;background:rgba(239,68,68,0.16);color:#ef4444;display:inline-flex;align-items:center;justify-content:center;">
              <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><circle cx="12" cy="12" r="10" fill="none" stroke="currentColor" stroke-width="2"/><polygon points="10 8 16 12 10 16 10 8"/></svg>
            </span>
            <div>
              <div style="font-size:1.06rem;font-weight:800;">Connected Accounts &rsaquo; YouTube Music</div>
              <div style="font-size:0.74rem;color:#9ba1b0;">Official YouTube Data API v3 (Metadata &amp; Sync)</div>
            </div>
          </div>
          <button type="button" onclick="VibeTunesYouTubeSync.close()" style="width:34px;height:34px;border-radius:50%;border:1px solid rgba(255,255,255,0.12);background:#1b1d28;color:#fff;font-size:1.1rem;cursor:pointer;">&times;</button>
        </div>
        <div id="vtYtErr" style="display:none;margin-bottom:12px;padding:10px 12px;border-radius:10px;background:rgba(239,68,68,0.14);border:1px solid rgba(239,68,68,0.35);color:#fca5a5;font-size:0.82rem;"></div>
        <div id="vtYtBody"></div>
      </div>`;
    el.addEventListener('click', (e) => { if (e.target === el) close(); });
    document.body.appendChild(el);
  }

  function showErr(msg) {
    const e = document.getElementById('vtYtErr');
    if (e) { e.textContent = msg; e.style.display = 'block'; }
  }

  function clearErr() {
    const e = document.getElementById('vtYtErr');
    if (e) e.style.display = 'none';
  }

  function fmtDate(iso) {
    if (!iso) return 'Never';
    try { return new Date(iso).toLocaleString(); } catch (e) { return iso; }
  }

  function render() {
    const body = document.getElementById('vtYtBody');
    if (!body) return;

    if (state.authState === 'loading') {
      body.innerHTML = '<div style="padding:36px 16px;text-align:center;color:#9ba1b0;font-size:0.86rem;">Checking your VibeTunes Firebase session...</div>';
      return;
    }

    if (state.authState === 'unauthenticated') {
      const signInAction = state.isApk
        ? "VibeTunesYouTubeSync.close(); if(typeof switchTab==='function') switchTab('account');"
        : "window.location.href='/login';";
      body.innerHTML = `
        <div style="background:#0d0e14;border:1px solid rgba(255,255,255,0.08);border-radius:16px;padding:24px;text-align:center;">
          <div style="font-size:1.02rem;font-weight:800;margin-bottom:6px;">Sign in to VibeTunes</div>
          <div style="font-size:0.82rem;color:#9ba1b0;max-width:420px;margin:0 auto 16px;line-height:1.5;">
            Sign in with your VibeTunes account first so we can securely link your YouTube Music playlists to your profile.
          </div>
          <button type="button" onclick="${signInAction}" style="padding:10px 20px;border-radius:999px;border:none;background:#272935;color:#f4f5f8;border:1px solid rgba(255,255,255,0.14);font-weight:800;font-size:0.86rem;cursor:pointer;">Sign In to VibeTunes</button>
        </div>`;
      return;
    }

    const st = state.status;
    if (!st) {
      body.innerHTML = '<div style="padding:32px;text-align:center;color:#9ba1b0;">Checking YouTube Music connection...</div>';
      return;
    }

    // A. Disconnected State
    if (!st.connected && st.connectionStatus === 'disconnected') {
      body.innerHTML = `
        <div style="background:#0d0e14;border:1px solid rgba(255,255,255,0.08);border-radius:16px;padding:22px;text-align:center;">
          <div style="width:56px;height:56px;margin:0 auto 12px;border-radius:50%;background:rgba(239,68,68,0.14);color:#ef4444;display:flex;align-items:center;justify-content:center;">
            <svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><polygon points="10 8 16 12 10 16 10 8" fill="currentColor"/></svg>
          </div>
          <div style="font-size:1.05rem;font-weight:800;margin-bottom:6px;">Connect YouTube Music</div>
          <div style="font-size:0.82rem;color:#9ba1b0;max-width:460px;margin:0 auto 14px;line-height:1.5;">
            Sign in with Google (<code style="color:#e4e4e7;">youtube.readonly</code>) to discover your playlists, match tracks against VibeTunes' authorized catalogue, and keep playlists synced automatically.
          </div>
          <div style="font-size:0.75rem;color:#a1a1aa;background:rgba(255,255,255,0.03);border:1px solid rgba(255,255,255,0.06);border-radius:10px;padding:10px;max-width:480px;margin:0 auto 16px;line-height:1.45;">
            <b>API Limitation:</b> The official YouTube Data API exposes your saved/created playlists, not personalized YouTube Music mixes, listening history, or private Liked Music collections.
          </div>
          <button type="button" onclick="VibeTunesYouTubeSync.connect()" style="padding:11px 22px;border-radius:999px;border:none;background:#fff;color:#090a0d;font-weight:800;font-size:0.88rem;cursor:pointer;">Connect Google Account</button>
        </div>`;
      return;
    }

    // D. Imported Playlist Detail Screen
    if (state.screen === 'playlist' && state.activePlaylistId) {
      const pl = (st.importedPlaylists || []).find(p => p.playlistId === state.activePlaylistId);
      if (!pl) { state.screen = 'status'; render(); return; }
      body.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:12px;">
          <button type="button" onclick="VibeTunesYouTubeSync.setScreen('status')" style="padding:7px 12px;border-radius:10px;border:1px solid rgba(255,255,255,0.12);background:#1b1d28;color:#fff;font-size:0.78rem;font-weight:700;cursor:pointer;">&larr; Back</button>
          <button type="button" onclick="VibeTunesYouTubeSync.syncNow('${esc(pl.playlistId)}')" style="padding:7px 12px;border-radius:10px;border:none;background:#272935;color:#f4f5f8;border:1px solid rgba(255,255,255,0.14);font-size:0.78rem;font-weight:700;cursor:pointer;">${state.syncing ? 'Syncing...' : 'Refresh / Sync'}</button>
        </div>
        <div style="display:flex;gap:12px;align-items:center;background:#0d0e14;border:1px solid rgba(255,255,255,0.08);border-radius:14px;padding:12px;margin-bottom:12px;">
          <img src="${esc(pl.thumbnail || './static/fallback_cover.svg')}" style="width:60px;height:60px;border-radius:10px;object-fit:cover;" onerror="this.src='./static/fallback_cover.svg';" />
          <div style="flex:1;min-width:0;">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <span style="font-size:0.98rem;font-weight:800;">${esc(pl.title)}</span>
              <span style="padding:2px 8px;border-radius:999px;background:rgba(239,68,68,0.15);color:#fca5a5;font-size:0.68rem;font-weight:700;">YouTube Music</span>
            </div>
            <div style="font-size:0.74rem;color:#9ba1b0;margin-top:4px;">${pl.matchedTracks} matched &bull; ${pl.ambiguousTracks || 0} ambiguous &bull; ${pl.unmatchedTracks} unmatched &bull; Synced ${esc(fmtDate(pl.lastSyncedAt))}</div>
          </div>
          <button type="button" onclick="VibeTunesYouTubeSync.playPlaylist('${esc(pl.playlistId)}')" style="padding:9px 14px;border-radius:999px;border:none;background:#1ed760;color:#090a0d;font-weight:800;font-size:0.78rem;cursor:pointer;">Play Matched</button>
        </div>
        <div style="max-height:330px;overflow-y:auto;border:1px solid rgba(255,255,255,0.08);border-radius:12px;">
          ${(pl.tracks || []).map(tr => {
            const badgeColor = tr.matchStatus === 'matched' ? '#1ed760' : (tr.matchStatus === 'ambiguous' ? '#facc15' : '#fca5a5');
            return `
              <div style="display:flex;align-items:center;gap:10px;padding:9px 12px;border-bottom:1px solid rgba(255,255,255,0.05);">
                <img src="${esc(tr.thumbnail || './static/fallback_cover.svg')}" style="width:40px;height:40px;border-radius:8px;object-fit:cover;flex-shrink:0;" onerror="this.src='./static/fallback_cover.svg';" />
                <div style="flex:1;min-width:0;">
                  <div style="font-size:0.82rem;font-weight:700;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(tr.title)}</div>
                  <div style="font-size:0.72rem;color:#9ba1b0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(tr.artist || 'Artist')}</div>
                </div>
                <span style="font-size:0.68rem;font-weight:700;color:${badgeColor};text-transform:uppercase;">${esc(tr.matchStatus)}${tr.confidence ? ` ${tr.confidence}%` : ''}</span>
                ${tr.matchStatus === 'matched' && tr.matchedTrack
                  ? `<button type="button" onclick="VibeTunesYouTubeSync.playSingle('${esc(pl.playlistId)}','${esc(tr.trackId)}')" style="padding:5px 10px;border-radius:8px;border:none;background:#272935;color:#f4f5f8;border:1px solid rgba(255,255,255,0.14);font-size:0.72rem;font-weight:700;cursor:pointer;">Play</button>`
                  : `<a href="${esc(tr.youtubeMusicUrl || 'https://music.youtube.com')}" target="_blank" rel="noopener noreferrer" style="padding:5px 9px;border-radius:8px;border:1px solid rgba(255,255,255,0.14);background:#1b1d28;color:#e4e4e7;font-size:0.7rem;font-weight:700;text-decoration:none;">Open in YT Music</a>`
                }
              </div>`;
          }).join('')}
        </div>`;
      return;
    }

    // C. Playlist Discovery & Multi-Select Import Screen
    if (state.screen === 'discover') {
      body.innerHTML = `
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:12px;">
          <button type="button" onclick="VibeTunesYouTubeSync.setScreen('status')" style="padding:7px 12px;border-radius:10px;border:1px solid rgba(255,255,255,0.12);background:#1b1d28;color:#fff;font-size:0.78rem;font-weight:700;cursor:pointer;">&larr; Back</button>
          <button type="button" onclick="VibeTunesYouTubeSync.importSelected()" ${state.importing ? 'disabled' : ''} style="padding:8px 16px;border-radius:999px;border:none;background:#1ed760;color:#090a0d;font-weight:800;font-size:0.8rem;cursor:pointer;">${state.importing ? 'Importing & Matching...' : `Import Selected (${state.selectedIds.size})`}</button>
        </div>
        <div style="font-size:0.74rem;color:#9ba1b0;margin-bottom:10px;">Select playlists to import and match against VibeTunes' authorized catalogue. Personalized mixes/Liked Music are excluded by YouTube API limits.</div>
        ${state.discovered.length === 0 ? '<div style="padding:26px;text-align:center;color:#9ba1b0;background:#0d0e14;border-radius:12px;">No playlists found on this YouTube account.</div>' : `
          <div style="max-height:340px;overflow-y:auto;border:1px solid rgba(255,255,255,0.08);border-radius:12px;">
            ${state.discovered.map(pl => `
              <label style="display:flex;align-items:center;gap:12px;padding:10px 12px;border-bottom:1px solid rgba(255,255,255,0.05);cursor:pointer;">
                <input type="checkbox" ${state.selectedIds.has(pl.playlistId) ? 'checked' : ''} onchange="VibeTunesYouTubeSync.toggleSelect('${esc(pl.playlistId)}', this.checked)" />
                <img src="${esc(pl.thumbnail || './static/fallback_cover.svg')}" style="width:46px;height:46px;border-radius:8px;object-fit:cover;" onerror="this.src='./static/fallback_cover.svg';" />
                <div style="flex:1;min-width:0;">
                  <div style="font-size:0.86rem;font-weight:700;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(pl.title)}</div>
                  <div style="font-size:0.72rem;color:#9ba1b0;">${pl.trackCount} tracks</div>
                </div>
              </label>
            `).join('')}
          </div>`}
      `;
      return;
    }

    // B. Connected State Dashboard
    const imported = st.importedPlaylists || [];
    body.innerHTML = `
      <div style="background:#0d0e14;border:1px solid rgba(255,255,255,0.08);border-radius:14px;padding:14px;margin-bottom:14px;">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;">
          <div style="display:flex;align-items:center;gap:10px;">
            <img src="${esc(st.channelThumb || './static/fallback_cover.svg')}" style="width:44px;height:44px;border-radius:50%;object-fit:cover;" onerror="this.src='./static/fallback_cover.svg';" />
            <div>
              <div style="font-size:0.92rem;font-weight:800;">${esc(st.accountName || 'Google Account')}</div>
              <div style="font-size:0.74rem;color:#9ba1b0;">Status: <b style="color:${st.connected ? '#1ed760' : '#fca5a5'};">${esc(st.connectionStatus)}</b> &bull; Last synced: ${esc(fmtDate(st.lastSyncedAt))}</div>
            </div>
          </div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;">
            <button type="button" onclick="VibeTunesYouTubeSync.syncNow()" style="padding:8px 14px;border-radius:999px;border:none;background:#272935;color:#f4f5f8;border:1px solid rgba(255,255,255,0.14);font-weight:800;font-size:0.78rem;cursor:pointer;">${state.syncing ? 'Syncing...' : 'Sync Now'}</button>
            <button type="button" onclick="VibeTunesYouTubeSync.discover()" style="padding:8px 14px;border-radius:999px;border:none;background:#1ed760;color:#090a0d;font-weight:800;font-size:0.78rem;cursor:pointer;">Discover Playlists</button>
          </div>
        </div>
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-top:12px;padding-top:10px;border-top:1px solid rgba(255,255,255,0.06);flex-wrap:wrap;">
          <label style="font-size:0.78rem;color:#d4d4d8;display:flex;align-items:center;gap:8px;">
            Auto-sync:
            <select onchange="VibeTunesYouTubeSync.updateSyncPrefs(this.value)" style="background:#151722;color:#fff;border:1px solid rgba(255,255,255,0.14);border-radius:8px;padding:4px 8px;font-size:0.78rem;">
              <option value="0" ${!st.autoSyncEnabled ? 'selected' : ''}>Off</option>
              <option value="6" ${st.autoSyncEnabled && st.autoSyncHours === 6 ? 'selected' : ''}>Every 6 hours</option>
              <option value="12" ${st.autoSyncEnabled && st.autoSyncHours === 12 ? 'selected' : ''}>Every 12 hours</option>
            </select>
          </label>
          <button type="button" onclick="VibeTunesYouTubeSync.disconnect()" style="padding:6px 12px;border-radius:8px;border:1px solid rgba(239,68,68,0.35);background:rgba(239,68,68,0.1);color:#fca5a5;font-size:0.75rem;font-weight:700;cursor:pointer;">Disconnect Google</button>
        </div>
      </div>

      <div style="font-size:0.86rem;font-weight:800;margin-bottom:8px;">Imported YouTube Music Playlists (${imported.length})</div>
      ${imported.length === 0 ? '<div style="padding:20px;text-align:center;color:#9ba1b0;background:#0d0e14;border-radius:12px;font-size:0.82rem;">No playlists imported yet. Tap <b>Discover Playlists</b> above to select playlists.</div>' : `
        <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:10px;">
          ${imported.map(pl => `
            <div onclick="VibeTunesYouTubeSync.openPlaylist('${esc(pl.playlistId)}')" style="background:#0d0e14;border:1px solid rgba(255,255,255,0.08);border-radius:12px;padding:10px;display:flex;gap:10px;align-items:center;cursor:pointer;">
              <img src="${esc(pl.thumbnail || './static/fallback_cover.svg')}" style="width:48px;height:48px;border-radius:8px;object-fit:cover;" onerror="this.src='./static/fallback_cover.svg';" />
              <div style="flex:1;min-width:0;">
                <div style="font-size:0.84rem;font-weight:700;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(pl.title)}</div>
                <div style="font-size:0.7rem;color:#9ba1b0;margin-top:2px;">${pl.matchedTracks}/${pl.totalTracks} matched</div>
              </div>
            </div>`).join('')}
        </div>`}
    `;
  }

  async function refreshStatus() {
    clearErr();
    state.authState = 'loading';
    render();
    try {
      const token = await getFirebaseIdToken();
      if (!token) {
        state.authState = 'unauthenticated';
        state.status = null;
        render();
        return;
      }
      state.authState = 'authenticated';
      const data = await apiFetch('/api/integrations/youtube/status');
      state.status = data;
      cacheLocal(data);
      mirrorToFirestore(data);
      // Periodic auto-sync check
      if (data.connected && data.autoSyncEnabled && data.lastSyncedAt) {
        const hrs = (Date.now() - new Date(data.lastSyncedAt).getTime()) / 3600000;
        if (hrs >= (data.autoSyncHours || 6) && (data.importedPlaylists || []).length > 0) {
          syncNow();
        }
      }
    } catch (e) {
      if (state.authState === 'unauthenticated') {
        state.status = null;
      } else {
        state.status = loadLocalCache() || { connected: false, connectionStatus: 'disconnected' };
        showErr(e.message);
      }
    }
    render();
  }

  async function connectGoogle() {
    clearErr();
    try {
      const token = await getFirebaseIdToken();
      if (!token) throw new Error('Sign in with your VibeTunes account before connecting YouTube Music.');
      const platform = state.isApk ? 'android' : 'web';
      const url = `${apiBase()}/api/integrations/youtube/connect?platform=${platform}&token=${encodeURIComponent(token)}`;
      if (state.isApk && global.AndroidBridge && global.AndroidBridge.openExternalUrl) {
        global.AndroidBridge.openExternalUrl(url);
      } else {
        global.location.href = url;
      }
    } catch (e) {
      showErr(e.message);
    }
  }

  async function discover() {
    clearErr();
    try {
      const data = await apiFetch('/api/integrations/youtube/playlists');
      state.discovered = data.playlists || [];
      state.selectedIds.clear();
      state.screen = 'discover';
      render();
    } catch (e) {
      showErr(e.message);
    }
  }

  async function importSelected() {
    if (!state.selectedIds.size) { showErr('Select at least one playlist.'); return; }
    clearErr();
    state.importing = true;
    render();
    try {
      await apiFetch('/api/integrations/youtube/import', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ playlistIds: Array.from(state.selectedIds) })
      });
      state.importing = false;
      state.screen = 'status';
      await refreshStatus();
    } catch (e) {
      state.importing = false;
      showErr(e.message);
      render();
    }
  }

  async function syncNow(playlistId) {
    clearErr();
    state.syncing = true;
    render();
    try {
      await apiFetch('/api/integrations/youtube/sync', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(playlistId ? { playlistId } : {})
      });
      state.syncing = false;
      await refreshStatus();
    } catch (e) {
      state.syncing = false;
      showErr(e.message);
      render();
    }
  }

  async function updateSyncPrefs(val) {
    const hrs = Number(val);
    try {
      await apiFetch('/api/integrations/youtube/sync', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          preferencesOnly: true,
          autoSyncEnabled: hrs > 0,
          autoSyncHours: hrs > 0 ? hrs : 6
        })
      });
      await refreshStatus();
    } catch (e) {
      showErr(e.message);
    }
  }

  async function disconnect() {
    if (!confirm('Disconnect your Google / YouTube Music account?')) return;
    const del = confirm('Also remove imported YouTube Music playlists from VibeTunes? (Cancel = keep imported playlists)');
    clearErr();
    try {
      await apiFetch(`/api/integrations/youtube/disconnect?deleteData=${del ? 'true' : 'false'}`, { method: 'DELETE' });
      state.screen = 'status';
      await refreshStatus();
    } catch (e) {
      showErr(e.message);
    }
  }

  function playTrackObj(track, queue) {
    if (typeof global.playTrackFromList === 'function') {
      global.playTrackFromList(track, queue, queue.indexOf(track));
    } else if (typeof global.playTrack === 'function') {
      global.playlistQueue = queue;
      global.currentQueueIndex = Math.max(0, queue.indexOf(track));
      global.playTrack(track);
    }
  }

  function close() {
    const m = document.getElementById('vtYtMusicModal');
    if (m) m.style.display = 'none';
  }

  global.__onYoutubeOAuthDeepLink = function (ok, msg) {
    open({ isApk: true });
    if (ok !== '1' && msg) showErr(`Google OAuth did not complete (${msg}).`);
  };

  function open(opts) {
    if (opts && opts.isApk) state.isApk = true;
    ensureModal();
    document.getElementById('vtYtMusicModal').style.display = 'flex';
    refreshStatus();
  }

  global.VibeTunesYouTubeSync = {
    open,
    close,
    connect: connectGoogle,
    discover,
    importSelected,
    syncNow,
    updateSyncPrefs,
    disconnect,
    setScreen: (s) => { state.screen = s; render(); },
    openPlaylist: (pid) => { state.activePlaylistId = pid; state.screen = 'playlist'; render(); },
    toggleSelect: (pid, chk) => { if (chk) state.selectedIds.add(pid); else state.selectedIds.delete(pid); render(); },
    playPlaylist: (pid) => {
      const pl = (state.status && state.status.importedPlaylists || []).find(p => p.playlistId === pid);
      if (!pl) return;
      const playable = (pl.tracks || []).filter(t => t.matchStatus === 'matched' && t.matchedTrack).map(t => t.matchedTrack);
      if (playable.length) playTrackObj(playable[0], playable);
    },
    playSingle: (pid, tid) => {
      const pl = (state.status && state.status.importedPlaylists || []).find(p => p.playlistId === pid);
      if (!pl) return;
      const playable = (pl.tracks || []).filter(t => t.matchStatus === 'matched' && t.matchedTrack).map(t => t.matchedTrack);
      const hit = (pl.tracks || []).find(t => t.trackId === tid);
      if (hit && hit.matchedTrack) playTrackObj(hit.matchedTrack, playable);
    }
  };

  // Auto-open if redirected back from Web OAuth callback (?yt_connected=1)
  if (typeof global.URLSearchParams !== 'undefined') {
    const sp = new URLSearchParams(global.location.search || '');
    if (sp.has('yt_connected')) {
      setTimeout(() => {
        open();
        if (sp.get('yt_connected') !== '1') showErr(`Google OAuth error: ${sp.get('yt_msg') || 'cancelled'}`);
      }, 450);
    }
  }
})(window);
