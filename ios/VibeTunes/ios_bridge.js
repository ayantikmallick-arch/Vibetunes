(function () {
  window.__IOS_PERSIST__ = window.__IOS_PERSIST__ || {};

  function post(action, payload) {
    try {
      if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.vibetunes) {
        window.webkit.messageHandlers.vibetunes.postMessage(Object.assign({ action: action }, payload || {}));
      }
    } catch (e) {}
  }

  window.AndroidBridge = {
    getPlatform: function () { return "ios"; },
    getAppVersion: function () { return window.__IOS_APP_VERSION__ || "1.0.9"; },
    isBackgroundPlayAllowed: function () { return true; },
    requestBackgroundPlayPermission: function () {
      post("showToast", { message: "Background & lock-screen playback is active on iOS" });
    },
    acquireWakeLock: function () {},
    releaseWakeLock: function () {},
    showToast: function (msg) { post("showToast", { message: String(msg || "") }); },
    openExternalUrl: function (url) { post("openExternalUrl", { url: String(url || "") }); },
    savePersistentValue: function (key, val) {
      if (!key) return;
      window.__IOS_PERSIST__[key] = String(val || "");
      post("savePersistentValue", { key: String(key), val: String(val || "") });
    },
    getPersistentValue: function (key) {
      return (key && window.__IOS_PERSIST__[key]) ? window.__IOS_PERSIST__[key] : "";
    },
    playNativeAudio: function (url, title, artist, album, imageUrl) {
      post("playNativeAudio", {
        url: String(url || ""),
        title: String(title || "VibeTunes"),
        artist: String(artist || "Artist"),
        album: String(album || ""),
        imageUrl: String(imageUrl || "")
      });
    },
    preloadNextNativeTrack: function (url, title, artist, album, imageUrl) {
      post("preloadNextNativeTrack", {
        url: String(url || ""),
        title: String(title || ""),
        artist: String(artist || ""),
        album: String(album || ""),
        imageUrl: String(imageUrl || "")
      });
    },
    toggleNativePlayPause: function () { post("toggleNativePlayPause"); },
    seekNativeAudio: function (posMs) { post("seekNativeAudio", { posMs: Number(posMs) || 0 }); },
    stopNativeAudio: function () { post("stopNativeAudio"); },
    updateMediaNotification: function (title, artist, album, imageUrl, isPlaying, durationMs, positionMs) {
      post("updateMediaNotification", {
        title: String(title || "VibeTunes"),
        artist: String(artist || "Artist"),
        album: String(album || ""),
        imageUrl: String(imageUrl || ""),
        isPlaying: !!isPlaying,
        durationMs: Number(durationMs) || 0,
        positionMs: Number(positionMs) || 0
      });
    }
  };
})();
