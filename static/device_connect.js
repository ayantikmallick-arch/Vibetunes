(function () {
  const BACKEND = 'https://vibetunes-six.vercel.app';
  const DEV_ID_KEY = 'vibetunes_device_id';
  const DEV_NAME_KEY = 'vibetunes_device_name';

  let deviceId = localStorage.getItem(DEV_ID_KEY);
  if (!deviceId) {
    deviceId = 'vt_' + Math.random().toString(36).slice(2, 10) + '_' + Date.now().toString(36);
    localStorage.setItem(DEV_ID_KEY, deviceId);
  }

  function detectPlatform() {
    if (window.AndroidBridge) return 'android';
    if (window.VT_WINDOWS_APP || (window.chrome && window.chrome.webview)) return 'windows';
    return 'web';
  }

  function defaultDeviceName(plat) {
    if (plat === 'android') return 'VibeTunes Android';
    if (plat === 'windows') return 'VibeTunes Windows';
    return 'VibeTunes Web';
  }

  const platform = detectPlatform();
  let deviceName = localStorage.getItem(DEV_NAME_KEY) || defaultDeviceName(platform);
  let cachedDevices = [];
  let modalOpen = false;

  function getUserEmail() {
    try {
      if (typeof apkCurrentUser !== 'undefined' && apkCurrentUser && apkCurrentUser.email) {
        return String(apkCurrentUser.email).trim().toLowerCase();
      }
      if (typeof currentUser !== 'undefined' && currentUser && currentUser.email) {
        return String(currentUser.email).trim().toLowerCase();
      }
      if (window.firebase && firebase.auth && firebase.auth().currentUser && firebase.auth().currentUser.email) {
        return String(firebase.auth().currentUser.email).trim().toLowerCase();
      }
      const raw = localStorage.getItem('vibetunes_apk_user');
      if (raw) {
        const u = JSON.parse(raw);
        if (u && u.email) return String(u.email).trim().toLowerCase();
      }
    } catch (_) {}
    return '';
  }

  function getLocalPlaybackSnapshot() {
    const tr = (typeof currentTrack !== 'undefined' && currentTrack) ? {
      id: currentTrack.id || '',
      title: currentTrack.title || currentTrack.song || 'Untitled',
      song: currentTrack.song || currentTrack.title || 'Untitled',
      artist: currentTrack.artist || currentTrack.primary_artists || 'Artist',
      primary_artists: currentTrack.primary_artists || currentTrack.artist || 'Artist',
      image: currentTrack.image || '',
      media_url: currentTrack.media_url || '',
      duration: currentTrack.duration || 0
    } : null;

    let playing = false;
    let pos = 0;
    let dur = 0;
    if (typeof apkUsingNativePlayer !== 'undefined' && apkUsingNativePlayer) {
      playing = !!(typeof apkNativeIsPlaying !== 'undefined' && apkNativeIsPlaying);
      pos = typeof apkNativePosition !== 'undefined' ? apkNativePosition : 0;
      dur = typeof apkNativeDuration !== 'undefined' ? apkNativeDuration : 0;
    } else if (typeof audioEl !== 'undefined' && audioEl) {
      playing = !audioEl.paused;
      pos = Number(audioEl.currentTime || 0) || 0;
      dur = Number(audioEl.duration || 0) || 0;
    }
    return { currentTrack: tr, isPlaying: playing, positionSec: pos, durationSec: dur };
  }

  function executeIncomingCommand(cmdObj) {
    if (!cmdObj || !cmdObj.command) return;
    const cmd = cmdObj.command;
    const payload = cmdObj.payload || {};
    try {
      if (cmd === 'togglePlayPause' && typeof togglePlayPause === 'function') {
        togglePlayPause();
      } else if (cmd === 'play') {
        if (typeof apkUsingNativePlayer !== 'undefined' && apkUsingNativePlayer) {
          if (!apkNativeIsPlaying && typeof togglePlayPause === 'function') togglePlayPause();
        } else if (typeof audioEl !== 'undefined' && audioEl && audioEl.paused) {
          audioEl.play().catch(() => {});
        }
      } else if (cmd === 'pause') {
        if (typeof apkUsingNativePlayer !== 'undefined' && apkUsingNativePlayer) {
          if (apkNativeIsPlaying && typeof togglePlayPause === 'function') togglePlayPause();
        } else if (typeof audioEl !== 'undefined' && audioEl && !audioEl.paused) {
          audioEl.pause();
        }
      } else if (cmd === 'next' && typeof playNextTrack === 'function') {
        playNextTrack();
      } else if (cmd === 'prev' && typeof playPrevTrack === 'function') {
        playPrevTrack();
      } else if (cmd === 'seek' && typeof seekToSeconds === 'function' && payload.seconds != null) {
        seekToSeconds(Number(payload.seconds));
      } else if (cmd === 'playTrack' && payload.track) {
        if (typeof playSingleTrack === 'function') playSingleTrack(payload.track);
        else if (typeof playTrack === 'function') playTrack(payload.track);
        else if (typeof mountAndPlayTrack === 'function') mountAndPlayTrack(payload.track, true);
      } else if (cmd === 'volume' && typeof audioEl !== 'undefined' && audioEl && payload.volume != null) {
        audioEl.volume = Math.max(0, Math.min(1, Number(payload.volume)));
      }
    } catch (e) {
      console.warn('Remote cmd error:', e);
    }
  }

  async function sendHeartbeat() {
    const email = getUserEmail();
    if (!email) return;
    const snap = getLocalPlaybackSnapshot();
    try {
      const res = await fetch(`${BACKEND}/api/devices/heartbeat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          email,
          deviceId,
          deviceName,
          platform,
          ...snap
        })
      });
      const data = await res.json();
      if (data && data.status) {
        if (Array.isArray(data.devices)) {
          cachedDevices = data.devices;
          updateConnectBadge();
          if (modalOpen) renderDevicesModalBody();
        }
        if (Array.isArray(data.commands) && data.commands.length > 0) {
          data.commands.forEach(executeIncomingCommand);
        }
      }
    } catch (_) {}
  }

  async function sendRemoteCommand(targetDeviceId, command, payload) {
    const email = getUserEmail();
    if (!email || !targetDeviceId) return;
    try {
      await fetch(`${BACKEND}/api/devices/command`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          email,
          targetDeviceId,
          command,
          payload: payload || {},
          fromDevice: deviceName
        })
      });
      if (window.AndroidBridge && window.AndroidBridge.showToast) {
        window.AndroidBridge.showToast('Sent to device');
      }
      setTimeout(sendHeartbeat, 450);
    } catch (_) {}
  }

  function ensureDevicesModalUi() {
    if (document.getElementById('vtDevicesModal')) return;
    const style = document.createElement('style');
    style.textContent = `
      .vt-connect-pill {
        position: fixed; right: 12px; top: 64px; z-index: 88;
        display: inline-flex; align-items: center; gap: 6px;
        background: #181b24; color: #e5e7eb; border: 1px solid rgba(255,255,255,0.12);
        border-radius: 999px; padding: 6px 11px; font-size: 0.74rem; font-weight: 700;
        cursor: pointer; box-shadow: 0 4px 12px rgba(0,0,0,0.4);
      }
      .vt-connect-dot { width: 7px; height: 7px; border-radius: 50%; background: #1ed760; }
      #vtDevicesModal {
        position: fixed; inset: 0; background: rgba(0,0,0,0.82); z-index: 960;
        display: none; align-items: center; justify-content: center; padding: 16px;
      }
      #vtDevicesModal.open { display: flex; }
      .vt-dev-card {
        width: 100%; max-width: 430px; max-height: 82vh; overflow-y: auto;
        background: #13151d; border: 1px solid #262a38; border-radius: 18px; padding: 16px;
        display: flex; flex-direction: column; gap: 12px; color: #fff;
      }
      .vt-dev-item {
        background: #1a1d28; border: 1px solid #2a2f40; border-radius: 12px; padding: 12px;
        display: flex; flex-direction: column; gap: 8px;
      }
      .vt-dev-ctrl-row { display: flex; gap: 8px; flex-wrap: wrap; }
      .vt-dev-btn {
        border: 1px solid #32384c; background: #232736; color: #fff; border-radius: 8px;
        padding: 6px 11px; font-size: 0.76rem; font-weight: 700; cursor: pointer;
      }
      .vt-dev-btn.primary { background: #1ed760; color: #090a0d; border-color: #1ed760; }
    `;
    document.head.appendChild(style);

    const btn = document.createElement('button');
    btn.id = 'vtConnectPillBtn';
    btn.className = 'vt-connect-pill';
    btn.type = 'button';
    btn.innerHTML = '<span class="vt-connect-dot"></span><span id="vtConnectPillText">Devices</span>';
    btn.onclick = openDevicesModal;
    document.body.appendChild(btn);

    const modal = document.createElement('div');
    modal.id = 'vtDevicesModal';
    modal.onclick = (e) => { if (e.target === modal) closeDevicesModal(); };
    modal.innerHTML = `
      <div class="vt-dev-card" onclick="event.stopPropagation()">
        <div style="display:flex;align-items:center;justify-content:space-between;">
          <div>
            <div style="font-size:1.02rem;font-weight:800;">Connect &amp; Control Devices</div>
            <div id="vtDevEmailLabel" style="font-size:0.74rem;color:#9ba1b0;"></div>
          </div>
          <button type="button" class="vt-dev-btn" onclick="window.VibeTunesConnect.close()">&times;</button>
        </div>
        <div id="vtDevicesModalList" style="display:flex;flex-direction:column;gap:10px;"></div>
        <div style="font-size:0.72rem;color:#9ba1b0;border-top:1px solid #262a38;padding-top:8px;">
          Tip: Open VibeTunes on your Android phone, Windows PC, or Web browser with the <strong>same email</strong> to control playback remotely.
        </div>
      </div>
    `;
    document.body.appendChild(modal);
  }

  function updateConnectBadge() {
    const lbl = document.getElementById('vtConnectPillText');
    const btn = document.getElementById('vtConnectPillBtn');
    const email = getUserEmail();
    if (!btn || !lbl) return;
    btn.style.display = 'inline-flex';
    const others = cachedDevices.filter(d => d.deviceId !== deviceId).length;
    lbl.textContent = !email ? 'Devices' : (others > 0 ? `Devices (${others + 1})` : 'Devices (1)');
  }

  function renderDevicesModalBody() {
    const list = document.getElementById('vtDevicesModalList');
    const emailEl = document.getElementById('vtDevEmailLabel');
    const email = getUserEmail();
    if (emailEl) emailEl.textContent = email ? `Signed in as ${email}` : 'Sign in with your email to control other devices';
    if (!list) return;
    if (!email) {
      list.innerHTML = '<div style="color:#9ba1b0;font-size:0.84rem;padding:12px 0;">Please sign in on your devices with the same email to link and control them.</div>';
      return;
    }
    const items = cachedDevices.length ? cachedDevices : [{ deviceId, deviceName, platform, ...getLocalPlaybackSnapshot() }];
    list.innerHTML = items.map(dev => {
      const isMe = dev.deviceId === deviceId;
      const platTag = String(dev.platform || 'web').toUpperCase();
      const trTitle = dev.currentTrack ? (dev.currentTrack.title || dev.currentTrack.song || 'Unknown') : 'Idle';
      const trArtist = dev.currentTrack ? (dev.currentTrack.artist || dev.currentTrack.primary_artists || '') : '';
      const hasLocalTrack = typeof currentTrack !== 'undefined' && currentTrack && currentTrack.media_url;
      return `
        <div class="vt-dev-item">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;">
            <div style="font-weight:800;font-size:0.9rem;">${dev.deviceName}${isMe ? ' (This Device)' : ''}</div>
            <span style="font-size:0.68rem;padding:2px 7px;border-radius:999px;background:#252a38;color:#1ed760;font-weight:700;">${platTag}</span>
          </div>
          <div style="font-size:0.78rem;color:#9ba1b0;">${dev.isPlaying ? 'Playing: ' : 'Paused: '}<strong style="color:#fff;">${trTitle}</strong>${trArtist ? ' · ' + trArtist : ''}</div>
          ${isMe ? '' : `
          <div class="vt-dev-ctrl-row">
            <button type="button" class="vt-dev-btn" onclick="window.VibeTunesConnect.cmd('${dev.deviceId}','prev')">Prev</button>
            <button type="button" class="vt-dev-btn primary" onclick="window.VibeTunesConnect.cmd('${dev.deviceId}','togglePlayPause')">${dev.isPlaying ? 'Pause' : 'Play'}</button>
            <button type="button" class="vt-dev-btn" onclick="window.VibeTunesConnect.cmd('${dev.deviceId}','next')">Next</button>
            ${hasLocalTrack ? `<button type="button" class="vt-dev-btn" onclick="window.VibeTunesConnect.sendCurrent('${dev.deviceId}')">Play My Song Here</button>` : ''}
          </div>`}
        </div>
      `;
    }).join('');
  }

  function openDevicesModal() {
    ensureDevicesModalUi();
    modalOpen = true;
    document.getElementById('vtDevicesModal').classList.add('open');
    renderDevicesModalBody();
    sendHeartbeat();
  }

  function closeDevicesModal() {
    modalOpen = false;
    const m = document.getElementById('vtDevicesModal');
    if (m) m.classList.remove('open');
  }

  window.VibeTunesConnect = {
    open: openDevicesModal,
    close: closeDevicesModal,
    cmd: (id, c, p) => sendRemoteCommand(id, c, p),
    sendCurrent: (id) => {
      if (typeof currentTrack !== 'undefined' && currentTrack) {
        sendRemoteCommand(id, 'playTrack', { track: currentTrack });
      }
    },
    refresh: sendHeartbeat
  };

  window.addEventListener('DOMContentLoaded', () => {
    ensureDevicesModalUi();
    updateConnectBadge();
    setTimeout(sendHeartbeat, 1200);
    setInterval(sendHeartbeat, 3000);
  });
})();
