/**
 * VibeTunes AI Mood DJ & Music Personality DNA (Web + Android APK)
 */
(function (global) {
  'use strict';

  const EVENTS_KEY = 'vt_listening_events_v1';
  const MOODS = [
    'Happy', 'Sad', 'Nostalgic', 'Romantic', 'Energetic',
    'Peaceful', 'Focus', 'Melancholic', 'Adventurous', 'Late Night'
  ];

  const state = {
    isApk: location.protocol === 'file:',
    activeTab: 'dj', // 'dj' | 'dna'
    selectedMood: 'Nostalgic',
    prompt: '',
    djLoading: false,
    djError: '',
    djTracks: [],
    djAiPowered: false,
    dnaRange: 'all',
    dnaLoading: false,
    dnaError: '',
    dnaData: null,
    lastTrackedKey: ''
  };

  function apiBase() {
    return (location.protocol === 'file:' || state.isApk) ? 'https://vibetunes-six.vercel.app' : '';
  }

  function esc(str) {
    return String(str == null ? '' : str)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  async function getAuthHeader() {
    try {
      if (global.firebase && firebase.apps && firebase.apps.length && firebase.auth && firebase.auth().currentUser) {
        const tok = await firebase.auth().currentUser.getIdToken();
        if (tok) return { 'Authorization': `Bearer ${tok}` };
      }
    } catch (e) {}
    return {};
  }

  function loadLocalEvents() {
    try { return JSON.parse(localStorage.getItem(EVENTS_KEY) || '[]'); } catch (e) { return []; }
  }

  function saveLocalEvents(arr) {
    try { localStorage.setItem(EVENTS_KEY, JSON.stringify(arr.slice(-1000))); } catch (e) {}
  }

  async function recordListeningEvent(track) {
    if (!track || !track.id) return;
    const now = Date.now();
    const tid = String(track.id);
    const dedupKey = `${tid}_${Math.floor(now / 60000)}`;
    if (state.lastTrackedKey === dedupKey) return;
    state.lastTrackedKey = dedupKey;

    const ev = {
      eventId: dedupKey,
      trackId: tid,
      title: track.title || track.song || 'Untitled',
      artist: track.artist || track.primary_artists || track.singers || 'Unknown',
      album: track.album || '',
      language: track.language || 'Hindi',
      genre: track.genre || 'Pop / Filmi',
      year: String(track.year || ''),
      timestamp: now
    };

    const events = loadLocalEvents();
    if (!events.some(e => e.eventId === dedupKey)) {
      events.push(ev);
      saveLocalEvents(events);
    }

    try {
      const authHdr = await getAuthHeader();
      fetch(`${apiBase()}/api/ai/events`, {
        method: 'POST',
        headers: Object.assign({ 'Content-Type': 'application/json' }, authHdr),
        body: JSON.stringify(ev)
      }).catch(() => {});
    } catch (e) {}
  }

  function hookPlaybackTracking() {
    if (typeof global.mountAndPlayTrack === 'function' && !global.mountAndPlayTrack.__vtAiHooked) {
      const orig = global.mountAndPlayTrack;
      global.mountAndPlayTrack = function (song) {
        recordListeningEvent(song);
        return orig.apply(this, arguments);
      };
      global.mountAndPlayTrack.__vtAiHooked = true;
    }
    if (typeof global.playTrack === 'function' && !global.playTrack.__vtAiHooked) {
      const origApk = global.playTrack;
      global.playTrack = function (track) {
        recordListeningEvent(track);
        return origApk.apply(this, arguments);
      };
      global.playTrack.__vtAiHooked = true;
    }
  }

  function ensureModal() {
    if (document.getElementById('vtAiStudioModal')) return;
    const el = document.createElement('div');
    el.id = 'vtAiStudioModal';
    el.style.cssText = 'position:fixed;inset:0;background:rgba(6,6,10,0.86);backdrop-filter:blur(8px);z-index:540;display:none;align-items:center;justify-content:center;padding:12px;';
    el.innerHTML = `
      <div style="width:100%;max-width:780px;max-height:90vh;overflow-y:auto;background:#09090d;border:1px solid rgba(168,85,247,0.22);border-radius:20px;padding:20px;color:#f4f5f8;box-shadow:0 24px 60px rgba(0,0,0,0.8);" onclick="event.stopPropagation()">
        <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:14px;flex-wrap:wrap;">
          <div style="display:flex;gap:8px;">
            <button type="button" id="vtAiTabDj" onclick="VibeTunesAI.switchTab('dj')" style="padding:8px 16px;border-radius:999px;border:none;font-weight:800;font-size:0.82rem;cursor:pointer;">AI Mood DJ</button>
            <button type="button" id="vtAiTabDna" onclick="VibeTunesAI.switchTab('dna')" style="padding:8px 16px;border-radius:999px;border:none;font-weight:800;font-size:0.82rem;cursor:pointer;">Music Personality DNA</button>
          </div>
          <button type="button" onclick="VibeTunesAI.close()" aria-label="Close" style="width:34px;height:34px;border-radius:50%;border:1px solid rgba(255,255,255,0.12);background:#161722;color:#fff;font-size:1.1rem;cursor:pointer;">&times;</button>
        </div>
        <div id="vtAiBody"></div>
      </div>`;
    el.addEventListener('click', (e) => { if (e.target === el) close(); });
    document.body.appendChild(el);
  }

  function playResolvedTracks(tracks, idx) {
    if (!tracks || !tracks.length) return;
    const t = tracks[idx || 0];
    if (typeof global.mountAndPlayTrack === 'function') {
      global.currentFeed = tracks;
      global.currentFeedIdx = idx || 0;
      global.mountAndPlayTrack(t, true);
    } else if (typeof global.playTrackFromList === 'function') {
      global.playTrackFromList(t, tracks, idx || 0);
    } else if (typeof global.playTrack === 'function') {
      global.playlistQueue = tracks;
      global.currentQueueIndex = idx || 0;
      global.playTrack(t);
    }
  }

  async function generateDjSession() {
    const inp = document.getElementById('vtDjPromptInput');
    if (inp) state.prompt = inp.value.trim();
    state.djLoading = true;
    state.djError = '';
    render();

    try {
      const authHdr = await getAuthHeader();
      const recentIds = loadLocalEvents().slice(-20).map(e => e.trackId);
      const res = await fetch(`${apiBase()}/api/ai/mood-dj`, {
        method: 'POST',
        headers: Object.assign({ 'Content-Type': 'application/json' }, authHdr),
        body: JSON.stringify({
          prompt: state.prompt,
          moodPreset: state.selectedMood,
          recentTrackIds: recentIds,
          likedTracks: (global.userLikedList || []).slice(0, 10)
        })
      });
      const data = await res.json();
      if (!res.ok || !data.status) throw new Error(data.error || 'Could not generate DJ session');
      state.djTracks = data.tracks || [];
      state.djAiPowered = !!data.aiPowered;
    } catch (e) {
      state.djError = e.message || 'Network error generating session.';
    }
    state.djLoading = false;
    render();
  }

  async function sendDjFeedback(trackId, action) {
    try {
      const authHdr = await getAuthHeader();
      await fetch(`${apiBase()}/api/ai/mood-dj/feedback`, {
        method: 'POST',
        headers: Object.assign({ 'Content-Type': 'application/json' }, authHdr),
        body: JSON.stringify({ trackId, action })
      });
      if (action === 'skip' || action === 'dislike') {
        state.djTracks = state.djTracks.filter(t => String(t.id) !== String(trackId));
        render();
      } else if (typeof global.showToast === 'function') {
        global.showToast('AI Mood DJ learned your preference');
      }
    } catch (e) {}
  }

  function saveDjPlaylist() {
    if (!state.djTracks.length) return;
    const name = `${state.selectedMood || 'AI Mood'} DJ Mix`;
    const id = 'ai_dj_' + Date.now();
    if (state.isApk && Array.isArray(global.userCustomPlaylists)) {
      global.userCustomPlaylists.unshift({
        id,
        name,
        image: state.djTracks[0].image || './static/fallback_cover.svg',
        tracks: state.djTracks
      });
      if (typeof global.saveUserCustomPlaylists === 'function') global.saveUserCustomPlaylists();
      if (typeof global.renderAccountView === 'function') global.renderAccountView();
    } else {
      const arr = JSON.parse(localStorage.getItem('vibetunes_custom_playlists_v1') || '[]');
      arr.unshift({ id, name, cover: state.djTracks[0].image || '/static/fallback_cover.svg', tracks: state.djTracks });
      localStorage.setItem('vibetunes_custom_playlists_v1', JSON.stringify(arr));
    }
    if (typeof global.showToast === 'function') global.showToast(`Saved "${name}" to Playlists`);
  }

  async function loadDna(range) {
    if (range) state.dnaRange = range;
    state.dnaLoading = true;
    state.dnaError = '';
    render();

    try {
      const authHdr = await getAuthHeader();
      const events = loadLocalEvents();
      const res = await fetch(`${apiBase()}/api/ai/personality-dna`, {
        method: 'POST',
        headers: Object.assign({ 'Content-Type': 'application/json' }, authHdr),
        body: JSON.stringify({ range: state.dnaRange, events })
      });
      const data = await res.json();
      if (!res.ok || !data.status) throw new Error(data.error || 'Could not analyze Music DNA');
      state.dnaData = data;
    } catch (e) {
      state.dnaError = e.message || 'Could not load Music Personality DNA.';
    }
    state.dnaLoading = false;
    render();
  }

  function renderDistBars(title, mapObj, color) {
    const entries = Object.entries(mapObj || {});
    if (!entries.length) return '';
    const maxV = Math.max(...entries.map(x => x[1]), 1);
    return `
      <div style="background:#12131a;border:1px solid rgba(255,255,255,0.08);border-radius:14px;padding:14px;">
        <div style="font-size:0.84rem;font-weight:800;margin-bottom:10px;">${esc(title)}</div>
        ${entries.map(([k, v]) => `
          <div style="margin-bottom:8px;">
            <div style="display:flex;justify-content:space-between;font-size:0.75rem;margin-bottom:3px;">
              <span>${esc(k)}</span><span style="color:#9ba1b0;">${v}</span>
            </div>
            <div style="height:6px;border-radius:999px;background:#1e202c;overflow:hidden;">
              <div style="height:100%;width:${Math.round((v / maxV) * 100)}%;background:${color};"></div>
            </div>
          </div>`).join('')}
      </div>`;
  }

  function buildShareCardCanvas() {
    const d = state.dnaData;
    if (!d || !d.hasData) return null;
    const p = d.personality;
    const s = d.measuredStats;
    const canvas = document.createElement('canvas');
    canvas.width = 1080;
    canvas.height = 1350;
    const ctx = canvas.getContext('2d');

    const grad = ctx.createLinearGradient(0, 0, 1080, 1350);
    grad.addColorStop(0, '#09090d');
    grad.addColorStop(0.55, '#19102b');
    grad.addColorStop(1, '#0c0d14');
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, 1080, 1350);

    ctx.strokeStyle = 'rgba(168,85,247,0.35)';
    ctx.lineWidth = 4;
    ctx.strokeRect(48, 48, 984, 1254);

    ctx.fillStyle = '#A855F7';
    ctx.font = 'bold 34px sans-serif';
    ctx.fillText('VIBETUNES  •  MUSIC PERSONALITY DNA', 96, 130);

    ctx.fillStyle = '#ffffff';
    ctx.font = 'bold 64px sans-serif';
    ctx.fillText(p.title, 96, 230);

    ctx.fillStyle = '#d4d4d8';
    ctx.font = '28px sans-serif';
    const words = p.aiDescription.split(' ');
    let line = '', y = 300;
    for (const w of words) {
      if ((line + w).length > 52) { ctx.fillText(line, 96, y); line = w + ' '; y += 42; }
      else line += w + ' ';
    }
    if (line) ctx.fillText(line, 96, y);

    const favGenre = Object.keys(s.genreDistribution || {})[0] || 'Pop / Filmi';
    const domMood = Object.keys(s.moodDistribution || {})[0] || 'Melodic';
    const topArtists = (s.topArtists || []).slice(0, 3).map(a => a.name).join(', ') || 'Various';

    ctx.fillStyle = '#a855f7';
    ctx.font = 'bold 26px sans-serif';
    ctx.fillText('TOP ARTISTS', 96, 540);
    ctx.fillStyle = '#ffffff';
    ctx.font = 'bold 36px sans-serif';
    ctx.fillText(topArtists.slice(0, 42), 96, 592);

    ctx.fillStyle = '#a855f7';
    ctx.font = 'bold 26px sans-serif';
    ctx.fillText('FAVOURITE GENRE', 96, 700);
    ctx.fillStyle = '#ffffff';
    ctx.font = 'bold 36px sans-serif';
    ctx.fillText(favGenre, 96, 752);

    ctx.fillStyle = '#a855f7';
    ctx.font = 'bold 26px sans-serif';
    ctx.fillText('DOMINANT MOOD', 96, 860);
    ctx.fillStyle = '#ffffff';
    ctx.font = 'bold 36px sans-serif';
    ctx.fillText(domMood, 96, 912);

    ctx.fillStyle = '#9ba1b0';
    ctx.font = '26px sans-serif';
    ctx.fillText(`Measured across ${s.totalPlays} plays • ${Math.round((s.discoveryRatio || 0) * 100)}% discovery rate`, 96, 1220);
    return canvas;
  }

  function downloadDnaCard() {
    const c = buildShareCardCanvas();
    if (!c) return;
    const a = document.createElement('a');
    a.download = 'vibetunes-music-dna.png';
    a.href = c.toDataURL('image/png');
    a.click();
  }

  async function shareDnaCard() {
    const c = buildShareCardCanvas();
    if (!c) return;
    c.toBlob(async (blob) => {
      if (blob && navigator.share && navigator.canShare) {
        try {
          const file = new File([blob], 'vibetunes-music-dna.png', { type: 'image/png' });
          if (navigator.canShare({ files: [file] })) {
            await navigator.share({ title: 'My VibeTunes Music DNA', files: [file] });
            return;
          }
        } catch (e) {}
      }
      downloadDnaCard();
    });
  }

  function render() {
    const djBtn = document.getElementById('vtAiTabDj');
    const dnaBtn = document.getElementById('vtAiTabDna');
    if (djBtn && dnaBtn) {
      djBtn.style.background = state.activeTab === 'dj' ? '#A855F7' : '#161722';
      djBtn.style.color = state.activeTab === 'dj' ? '#fff' : '#9ba1b0';
      dnaBtn.style.background = state.activeTab === 'dna' ? '#A855F7' : '#161722';
      dnaBtn.style.color = state.activeTab === 'dna' ? '#fff' : '#9ba1b0';
    }
    const body = document.getElementById('vtAiBody');
    if (!body) return;

    if (state.activeTab === 'dj') {
      body.innerHTML = `
        <div style="background:linear-gradient(135deg,#141320,#0e0f16);border:1px solid rgba(168,85,247,0.22);border-radius:16px;padding:16px;margin-bottom:14px;">
          <div style="display:flex;align-items:center;gap:14px;margin-bottom:12px;">
            <div style="width:52px;height:52px;border-radius:50%;background:radial-gradient(circle,#A855F7 0%,#3b0764 70%);display:flex;align-items:center;justify-content:center;flex-shrink:0;border:2px solid rgba(216,180,254,0.45);">
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#fff" stroke-width="2"><circle cx="12" cy="12" r="2"/><path d="M16.24 7.76a6 6 0 0 1 0 8.49m-8.48-.01a6 6 0 0 1 0-8.49m11.31-2.82a10 10 0 0 1 0 14.14m-14.14 0a10 10 0 0 1 0-14.14"/></svg>
            </div>
            <div>
              <div style="font-size:1.05rem;font-weight:800;">AI Mood DJ</div>
              <div style="font-size:0.76rem;color:#9ba1b0;">Describe a feeling, scene, or artist style — resolved to real playable tracks.</div>
            </div>
          </div>

          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px;">
            <input id="vtDjPromptInput" value="${esc(state.prompt)}" placeholder="e.g. I feel nostalgic but want something energetic..." style="flex:1;min-width:210px;padding:10px 12px;border-radius:12px;background:#09090d;border:1px solid rgba(255,255,255,0.12);color:#fff;font-size:0.86rem;" />
            <button type="button" onclick="VibeTunesAI.generateDj()" ${state.djLoading ? 'disabled' : ''} style="padding:10px 18px;border-radius:12px;border:none;background:#A855F7;color:#fff;font-weight:800;font-size:0.84rem;cursor:pointer;">${state.djLoading ? 'Curating...' : 'Generate Session'}</button>
          </div>

          <div style="display:flex;flex-wrap:wrap;gap:6px;">
            ${MOODS.map(m => `<button type="button" onclick="VibeTunesAI.setMood('${m}')" style="padding:6px 11px;border-radius:999px;border:1px solid ${state.selectedMood === m ? '#A855F7' : 'rgba(255,255,255,0.1)'};background:${state.selectedMood === m ? 'rgba(168,85,247,0.22)' : '#14151e'};color:${state.selectedMood === m ? '#e9d5ff' : '#a1a1aa'};font-size:0.74rem;font-weight:700;cursor:pointer;">${m}</button>`).join('')}
          </div>
        </div>

        ${state.djError ? `<div style="padding:10px 12px;border-radius:10px;background:rgba(239,68,68,0.14);color:#fca5a5;font-size:0.82rem;margin-bottom:12px;">${esc(state.djError)}</div>` : ''}

        ${state.djTracks.length ? `
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px;flex-wrap:wrap;">
            <div style="font-size:0.86rem;font-weight:800;">Curated Session (${state.djTracks.length} tracks)</div>
            <div style="display:flex;gap:8px;">
              <button type="button" onclick="VibeTunesAI.playDjAll()" style="padding:7px 13px;border-radius:999px;border:none;background:#1ed760;color:#090a0d;font-weight:800;font-size:0.76rem;cursor:pointer;">Play Session</button>
              <button type="button" onclick="VibeTunesAI.saveDj()" style="padding:7px 13px;border-radius:999px;border:1px solid rgba(168,85,247,0.45);background:rgba(168,85,247,0.14);color:#e9d5ff;font-weight:700;font-size:0.76rem;cursor:pointer;">Save Playlist</button>
              <button type="button" onclick="VibeTunesAI.generateDj()" style="padding:7px 13px;border-radius:999px;border:1px solid rgba(255,255,255,0.14);background:#161722;color:#fff;font-weight:700;font-size:0.76rem;cursor:pointer;">Regenerate</button>
            </div>
          </div>
          <div style="display:flex;flex-direction:column;gap:8px;">
            ${state.djTracks.map((tr, i) => `
              <div style="background:#12131a;border:1px solid rgba(255,255,255,0.08);border-radius:12px;padding:10px;display:flex;align-items:center;gap:10px;">
                <img src="${esc(tr.image || './static/fallback_cover.svg')}" style="width:48px;height:48px;border-radius:8px;object-fit:cover;flex-shrink:0;" />
                <div style="flex:1;min-width:0;cursor:pointer;" onclick="VibeTunesAI.playDjIndex(${i})">
                  <div style="font-size:0.86rem;font-weight:700;color:#fff;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${esc(tr.title || tr.song)}</div>
                  <div style="font-size:0.74rem;color:#9ba1b0;">${esc(tr.artist || tr.primary_artists || '')}</div>
                  <div style="font-size:0.7rem;color:#c084fc;margin-top:2px;">${esc(tr.aiReason || '')}</div>
                </div>
                <button type="button" onclick="VibeTunesAI.feedback('${esc(tr.id)}','like')" title="Like" style="padding:6px 9px;border-radius:8px;border:1px solid rgba(30,215,96,0.3);background:rgba(30,215,96,0.1);color:#1ed760;font-size:0.72rem;cursor:pointer;">&hearts;</button>
                <button type="button" onclick="VibeTunesAI.feedback('${esc(tr.id)}','skip')" title="Skip" style="padding:6px 9px;border-radius:8px;border:1px solid rgba(255,255,255,0.12);background:#1b1d28;color:#fca5a5;font-size:0.72rem;cursor:pointer;">Skip</button>
              </div>`).join('')}
          </div>`
        : `<div style="padding:26px;text-align:center;color:#9ba1b0;background:#12131a;border:1px solid rgba(255,255,255,0.06);border-radius:14px;font-size:0.84rem;">${state.djLoading ? 'Finding real tracks matching your mood...' : 'Pick a mood preset or describe your vibe, then tap <b>Generate Session</b>.'}</div>`}
      `;
      return;
    }

    // Music Personality DNA
    const ranges = [['7d', 'Last 7 days'], ['30d', 'Last 30 days'], ['6m', 'Last 6 months'], ['all', 'All time']];
    const d = state.dnaData;
    body.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:14px;">
        <div style="display:flex;gap:6px;flex-wrap:wrap;">
          ${ranges.map(([k, lbl]) => `<button type="button" onclick="VibeTunesAI.loadDna('${k}')" style="padding:6px 12px;border-radius:999px;border:1px solid ${state.dnaRange === k ? '#A855F7' : 'rgba(255,255,255,0.12)'};background:${state.dnaRange === k ? 'rgba(168,85,247,0.22)' : '#14151e'};color:#fff;font-size:0.74rem;font-weight:700;cursor:pointer;">${lbl}</button>`).join('')}
        </div>
        ${d && d.hasData ? `
          <div style="display:flex;gap:8px;">
            <button type="button" onclick="VibeTunesAI.downloadCard()" style="padding:7px 12px;border-radius:999px;border:none;background:#A855F7;color:#fff;font-weight:800;font-size:0.75rem;cursor:pointer;">Download DNA Card</button>
            <button type="button" onclick="VibeTunesAI.shareCard()" style="padding:7px 12px;border-radius:999px;border:1px solid rgba(255,255,255,0.14);background:#161722;color:#fff;font-weight:700;font-size:0.75rem;cursor:pointer;">Share</button>
          </div>` : ''}
      </div>

      ${state.dnaError ? `<div style="padding:10px;border-radius:10px;background:rgba(239,68,68,0.14);color:#fca5a5;font-size:0.82rem;margin-bottom:12px;">${esc(state.dnaError)}</div>` : ''}
      ${state.dnaLoading ? '<div style="padding:36px;text-align:center;color:#9ba1b0;">Analyzing your real listening events...</div>' :
        (!d || !d.hasData) ? '<div style="padding:30px;text-align:center;color:#9ba1b0;background:#12131a;border-radius:14px;">Play a few songs first to generate your measured Music Personality DNA.</div>' : `
          <div style="background:linear-gradient(135deg,#18122b,#12131a);border:1px solid rgba(168,85,247,0.3);border-radius:16px;padding:16px;margin-bottom:14px;">
            <span style="padding:3px 9px;border-radius:999px;background:rgba(168,85,247,0.2);color:#d8b4fe;font-size:0.68rem;font-weight:800;">AI INTERPRETATION</span>
            <div style="font-size:1.3rem;font-weight:800;margin-top:8px;">${esc(d.personality.title)}</div>
            <div style="font-size:0.84rem;color:#e4e4e7;margin-top:6px;line-height:1.5;">${esc(d.personality.aiDescription)}</div>
            <div style="font-size:0.72rem;color:#9ba1b0;margin-top:6px;">Classification rule: ${esc(d.personality.criteria)}</div>
          </div>

          <div style="font-size:0.72rem;font-weight:800;color:#9ba1b0;text-transform:uppercase;margin:8px 2px;">Measured Statistics (${d.measuredStats.totalPlays} plays &bull; ${Math.round(d.measuredStats.discoveryRatio * 100)}% discovery)</div>
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin-bottom:12px;">
            ${renderDistBars('Top 5 Artists', Object.fromEntries((d.measuredStats.topArtists || []).map(a => [a.name, a.plays])), '#A855F7')}
            ${renderDistBars('Top 5 Songs', Object.fromEntries((d.measuredStats.topSongs || []).map(s => [s.title, s.plays])), '#1ed760')}
            ${renderDistBars('Mood Distribution', d.measuredStats.moodDistribution, '#ec4899')}
            ${renderDistBars('Language Distribution', d.measuredStats.languageDistribution, '#38bdf8')}
            ${renderDistBars('Genre Distribution', d.measuredStats.genreDistribution, '#f59e0b')}
            ${renderDistBars('Favourite Periods', d.measuredStats.favouritePeriods, '#818cf8')}
          </div>
          ${(d.measuredStats.newlyDiscoveredArtists || []).length ? `<div style="background:#12131a;border:1px solid rgba(255,255,255,0.08);border-radius:12px;padding:12px;font-size:0.78rem;color:#d4d4d8;"><b>Newly Discovered Artists:</b> ${esc(d.measuredStats.newlyDiscoveredArtists.join(', '))}</div>` : ''}
        `}
    `;
  }

  function open(tab, opts) {
    if (opts && opts.isApk) state.isApk = true;
    hookPlaybackTracking();
    ensureModal();
    state.activeTab = tab === 'dna' ? 'dna' : 'dj';
    document.getElementById('vtAiStudioModal').style.display = 'flex';
    if (state.activeTab === 'dna' && !state.dnaData) loadDna(state.dnaRange);
    else render();
  }

  function close() {
    const m = document.getElementById('vtAiStudioModal');
    if (m) m.style.display = 'none';
  }

  global.VibeTunesAI = {
    open,
    close,
    switchTab: (t) => { state.activeTab = t; if (t === 'dna' && !state.dnaData) loadDna(state.dnaRange); else render(); },
    setMood: (m) => { state.selectedMood = m; render(); },
    generateDj: generateDjSession,
    playDjAll: () => playResolvedTracks(state.djTracks, 0),
    playDjIndex: (i) => playResolvedTracks(state.djTracks, i),
    feedback: sendDjFeedback,
    saveDj: saveDjPlaylist,
    loadDna,
    downloadCard: downloadDnaCard,
    shareCard: shareDnaCard
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', hookPlaybackTracking);
  } else {
    hookPlaybackTracking();
  }
})(window);
