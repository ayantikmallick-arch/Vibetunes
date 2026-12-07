package com.vibetunes.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.MediaMetadata;
import android.media.MediaPlayer;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.os.Process;

import java.io.File;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;

public class MediaPlaybackService extends Service {

    public static final String CHANNEL_ID = "vibetunes_media_channel";
    public static final int NOTIFICATION_ID = 4041;

    public static final String ACTION_UPDATE = "com.vibetunes.app.ACTION_UPDATE";
    public static final String ACTION_PLAY_URL = "com.vibetunes.app.ACTION_PLAY_URL";
    public static final String ACTION_PRELOAD_NEXT = "com.vibetunes.app.ACTION_PRELOAD_NEXT";
    public static final String ACTION_TOGGLE_NATIVE = "com.vibetunes.app.ACTION_TOGGLE_NATIVE";
    public static final String ACTION_SEEK_NATIVE = "com.vibetunes.app.ACTION_SEEK_NATIVE";
    public static final String ACTION_STOP_NATIVE = "com.vibetunes.app.ACTION_STOP_NATIVE";
    public static final String ACTION_PLAY_PAUSE = "com.vibetunes.app.ACTION_PLAY_PAUSE";
    public static final String ACTION_NEXT = "com.vibetunes.app.ACTION_NEXT";
    public static final String ACTION_PREV = "com.vibetunes.app.ACTION_PREV";
    public static final String ACTION_STOP = "com.vibetunes.app.ACTION_STOP";

    private MediaSession mediaSession;
    private MediaPlayer mediaPlayer;
    private static volatile boolean sNativePlaying = false;
    private boolean usingNativePlayer = false;

    public static boolean isNativePlaying() {
        return sNativePlaying;
    }
    private boolean nativePrepared = false;
    private boolean pendingPauseBeforePrepared = false;
    private String lastStreamUrl = "";

    private PowerManager.WakeLock wakeLock;
    private WifiManager.WifiLock wifiLock;
    private NotificationManager notificationManager;
    private AudioManager audioManager;
    private AudioFocusRequest audioFocusRequest;
    private boolean pausedByTransientFocus = false;
    private boolean noisyReceiverRegistered = false;
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService artExecutor = Executors.newSingleThreadExecutor();

    private final BroadcastReceiver noisyAudioReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            if (AudioManager.ACTION_AUDIO_BECOMING_NOISY.equals(intent.getAction())) {
                pauseForAudioFocus(false);
            }
        }
    };

    private AudioManager.OnAudioFocusChangeListener audioFocusListener;

    private String currentTitle = "VibeTunes";
    private String currentArtist = "Streaming Music";
    private String currentAlbum = "";
    private String currentImageUrl = "";
    private Bitmap currentArtBitmap = null;
    private boolean currentIsPlaying = false;
    private long currentDurationMs = 0;
    private long currentPositionMs = 0;
    private String lastNotifSignature = "";
    private boolean isForegroundStarted = false;

    private String nextUrl = "";
    private String nextTitle = "";
    private String nextArtist = "";
    private String nextAlbum = "";
    private String nextImageUrl = "";

    private final Runnable progressTicker = new Runnable() {
        @Override
        public void run() {
            if (usingNativePlayer && nativePrepared && mediaPlayer != null && currentIsPlaying) {
                try {
                    long pos = mediaPlayer.getCurrentPosition();
                    long dur = mediaPlayer.getDuration();
                    currentPositionMs = pos;
                    if (dur > 0) currentDurationMs = dur;
                    updatePlaybackStateOnly();
                    if (MainActivity.isInForeground()) {
                        MainActivity.dispatchNativeTimeUpdate(pos / 1000.0, dur / 1000.0);
                    }
                } catch (Exception ignored) {}
                mainHandler.postDelayed(this, MainActivity.isInForeground() ? 500 : 1000);
            }
        }
    };

    @Override
    public void onCreate() {
        super.onCreate();
        try { Process.setThreadPriority(Process.THREAD_PRIORITY_AUDIO); } catch (Exception ignored) {}
        notificationManager = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        audioManager = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
        audioFocusListener = focusChange -> {
            if (focusChange == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK) {
                if (usingNativePlayer && nativePrepared && mediaPlayer != null) {
                    try { mediaPlayer.setVolume(0.22f, 0.22f); } catch (Exception ignored) {}
                }
                MainActivity.dispatchAudioDuck(true);
            } else if (focusChange == AudioManager.AUDIOFOCUS_GAIN) {
                if (usingNativePlayer && nativePrepared && mediaPlayer != null) {
                    try { mediaPlayer.setVolume(1.0f, 1.0f); } catch (Exception ignored) {}
                    if (pausedByTransientFocus && !currentIsPlaying) {
                        pausedByTransientFocus = false;
                        toggleNative();
                    }
                } else if (pausedByTransientFocus) {
                    pausedByTransientFocus = false;
                    MainActivity.dispatchMediaAction("play");
                }
                MainActivity.dispatchAudioDuck(false);
            } else if (focusChange == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT) {
                pauseForAudioFocus(true);
            } else if (focusChange == AudioManager.AUDIOFOCUS_LOSS) {
                pauseForAudioFocus(false);
            }
        };
        createNotificationChannel();
        try {
            registerReceiver(noisyAudioReceiver, new IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY));
            noisyReceiverRegistered = true;
        } catch (Exception ignored) {}

        mediaSession = new MediaSession(this, "VibeTunesMediaSession");
        mediaSession.setFlags(
                MediaSession.FLAG_HANDLES_MEDIA_BUTTONS |
                MediaSession.FLAG_HANDLES_TRANSPORT_CONTROLS
        );
        mediaSession.setCallback(new MediaSession.Callback() {
            @Override
            public void onPlay() {
                handlePlayPauseAction();
            }

            @Override
            public void onPause() {
                handlePlayPauseAction();
            }

            @Override
            public void onSkipToNext() {
                MainActivity.dispatchMediaAction("next");
            }

            @Override
            public void onSkipToPrevious() {
                MainActivity.dispatchMediaAction("prev");
            }

            @Override
            public void onSeekTo(long pos) {
                if (usingNativePlayer && nativePrepared && mediaPlayer != null) {
                    seekNative(pos);
                } else {
                    MainActivity.dispatchMediaSeek(pos);
                }
            }
        });
        mediaSession.setActive(true);

        PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
        if (pm != null) {
            wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "VibeTunes::MediaServiceWakeLock");
        }
        WifiManager wm = (WifiManager) getApplicationContext().getSystemService(Context.WIFI_SERVICE);
        if (wm != null) {
            wifiLock = wm.createWifiLock(WifiManager.WIFI_MODE_FULL_HIGH_PERF, "VibeTunes::MediaWifiLock");
        }
    }

    private void requestPlaybackAudioFocus() {
        if (audioManager == null) return;
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                if (audioFocusRequest == null) {
                    audioFocusRequest = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                            .setAudioAttributes(new AudioAttributes.Builder()
                                    .setUsage(AudioAttributes.USAGE_MEDIA)
                                    .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                                    .build())
                            .setWillPauseWhenDucked(false)
                            .setAcceptsDelayedFocusGain(true)
                            .setOnAudioFocusChangeListener(audioFocusListener, mainHandler)
                            .build();
                }
                audioManager.requestAudioFocus(audioFocusRequest);
            } else {
                audioManager.requestAudioFocus(audioFocusListener, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN);
            }
        } catch (Exception ignored) {}
    }

    private void abandonPlaybackAudioFocus() {
        if (audioManager == null) return;
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && audioFocusRequest != null) {
                audioManager.abandonAudioFocusRequest(audioFocusRequest);
            } else {
                audioManager.abandonAudioFocus(audioFocusListener);
            }
        } catch (Exception ignored) {}
    }

    private void pauseForAudioFocus(boolean isTransient) {
        // Keep notification & player intact; only pause playback cleanly
        pausedByTransientFocus = isTransient && currentIsPlaying;
        if (usingNativePlayer && nativePrepared && mediaPlayer != null && currentIsPlaying) {
            try {
                mediaPlayer.pause();
                currentIsPlaying = false;
                mainHandler.removeCallbacks(progressTicker);
                updateSessionAndNotification();
                MainActivity.dispatchNativePlaybackState(false, currentPositionMs / 1000.0, currentDurationMs / 1000.0);
            } catch (Exception ignored) {}
        } else if (currentIsPlaying) {
            currentIsPlaying = false;
            updateSessionAndNotification();
            MainActivity.dispatchMediaAction("pause");
        }
    }

    private void handlePlayPauseAction() {
        if (usingNativePlayer && nativePrepared && mediaPlayer != null) {
            toggleNative();
        } else {
            MainActivity.dispatchMediaAction("togglePlayPause");
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent == null) {
            return START_STICKY;
        }
        String action = intent.getAction();
        if (ACTION_STOP.equals(action)) {
            releaseNativePlayer();
            releaseLocks();
            stopForeground(true);
            isForegroundStarted = false;
            stopSelf();
            return START_NOT_STICKY;
        } else if (ACTION_PLAY_PAUSE.equals(action) || ACTION_TOGGLE_NATIVE.equals(action)) {
            handlePlayPauseAction();
            return START_STICKY;
        } else if (ACTION_NEXT.equals(action)) {
            MainActivity.dispatchMediaAction("next");
            return START_STICKY;
        } else if (ACTION_PREV.equals(action)) {
            MainActivity.dispatchMediaAction("prev");
            return START_STICKY;
        } else if (ACTION_SEEK_NATIVE.equals(action)) {
            long posMs = intent.getLongExtra("positionMs", 0);
            seekNative(posMs);
            return START_STICKY;
        } else if (ACTION_STOP_NATIVE.equals(action)) {
            releaseNativePlayer();
            return START_STICKY;
        } else if (ACTION_PRELOAD_NEXT.equals(action)) {
            nextUrl = intent.getStringExtra("url") != null ? intent.getStringExtra("url") : "";
            nextTitle = intent.getStringExtra("title") != null ? intent.getStringExtra("title") : "";
            nextArtist = intent.getStringExtra("artist") != null ? intent.getStringExtra("artist") : "";
            nextAlbum = intent.getStringExtra("album") != null ? intent.getStringExtra("album") : "";
            nextImageUrl = intent.getStringExtra("imageUrl") != null ? intent.getStringExtra("imageUrl") : "";
            return START_STICKY;
        } else if (ACTION_PLAY_URL.equals(action)) {
            String url = intent.getStringExtra("url");
            applyTrackMetadataFromIntent(intent);
            if (url != null && !url.isEmpty()) {
                startNativePlayback(url);
            }
            return START_STICKY;
        }

        // ACTION_UPDATE (used for YT fallback or metadata updates)
        applyTrackMetadataFromIntent(intent);
        boolean playing = intent.getBooleanExtra("isPlaying", false);
        long dur = intent.getLongExtra("durationMs", 0);
        long pos = intent.getLongExtra("positionMs", 0);
        if (!usingNativePlayer) {
            currentIsPlaying = playing;
            if (dur > 0) currentDurationMs = dur;
            if (pos >= 0) currentPositionMs = pos;
            if (currentIsPlaying) acquireLocks(); else releaseLocks();
        }
        updateSessionAndNotification();
        return START_STICKY;
    }

    private void applyTrackMetadataFromIntent(Intent intent) {
        String t = intent.getStringExtra("title");
        String a = intent.getStringExtra("artist");
        String al = intent.getStringExtra("album");
        String img = intent.getStringExtra("imageUrl");

        boolean trackChanged = false;
        if (t != null && !t.isEmpty() && !t.equals(currentTitle)) {
            currentTitle = t;
            trackChanged = true;
        } else if (t != null && !t.isEmpty()) {
            currentTitle = t;
        }
        if (a != null && !a.isEmpty() && !a.equals(currentArtist)) {
            currentArtist = a;
            trackChanged = true;
        } else if (a != null && !a.isEmpty()) {
            currentArtist = a;
        }
        if (al != null) currentAlbum = al;

        String cleanImg = img != null ? img.trim().replace("http://", "https://") : "";
        boolean imageChanged = !cleanImg.isEmpty() && !cleanImg.equals(currentImageUrl);
        if (imageChanged || (trackChanged && cleanImg.isEmpty())) {
            currentArtBitmap = null;
            currentImageUrl = cleanImg;
        }
        if (imageChanged && cleanImg.startsWith("http")) {
            fetchAlbumArtAsync(cleanImg);
        }
    }

    private ServerSocket proxyServer;
    private volatile boolean proxyActive = false;
    private final AtomicLong proxyTotalLen = new AtomicLong(-1);
    private final AtomicLong proxyDownloadedLen = new AtomicLong(0);
    private final AtomicBoolean proxyDone = new AtomicBoolean(false);
    private File proxyCacheFile;

    private void stopStreamProxy() {
        proxyActive = false;
        if (proxyServer != null) {
            try { proxyServer.close(); } catch (Exception ignored) {}
            proxyServer = null;
        }
    }

    private String startStreamProxy(final String remoteUrl) {
        stopStreamProxy();
        if (remoteUrl == null || !remoteUrl.startsWith("http") || remoteUrl.contains(".m3u8")) {
            return remoteUrl;
        }
        try {
            proxyCacheFile = new File(getCacheDir(), "vt_active_stream.bin");
            if (proxyCacheFile.exists()) proxyCacheFile.delete();
            proxyTotalLen.set(-1);
            proxyDownloadedLen.set(0);
            proxyDone.set(false);
            proxyActive = true;
            proxyServer = new ServerSocket(0, 8, InetAddress.getByName("127.0.0.1"));
            final int port = proxyServer.getLocalPort();

            Thread dlThread = new Thread(() -> {
                try { Process.setThreadPriority(Process.THREAD_PRIORITY_AUDIO); } catch (Exception ignored) {}
                HttpURLConnection conn = null;
                try (RandomAccessFile raf = new RandomAccessFile(proxyCacheFile, "rw")) {
                    conn = (HttpURLConnection) new URL(remoteUrl).openConnection();
                    conn.setConnectTimeout(8000);
                    conn.setReadTimeout(12000);
                    conn.setRequestProperty("User-Agent", "VibeTunesAndroid/1.1");
                    long len = conn.getContentLengthLong();
                    proxyTotalLen.set(len);
                    try (InputStream is = conn.getInputStream()) {
                        byte[] buf = new byte[65536];
                        int n;
                        while (proxyActive && (n = is.read(buf)) != -1) {
                            synchronized (proxyCacheFile) {
                                raf.write(buf, 0, n);
                                proxyDownloadedLen.addAndGet(n);
                            }
                        }
                    }
                } catch (Exception ignored) {
                } finally {
                    proxyDone.set(true);
                    if (conn != null) conn.disconnect();
                }
            }, "VT-StreamBuffer");
            dlThread.setPriority(Thread.MAX_PRIORITY);
            dlThread.start();

            Thread srvThread = new Thread(() -> {
                while (proxyActive && proxyServer != null && !proxyServer.isClosed()) {
                    try {
                        final Socket sock = proxyServer.accept();
                        new Thread(() -> serveProxyClient(sock)).start();
                    } catch (Exception ignored) { break; }
                }
            }, "VT-ProxyAccept");
            srvThread.start();

            return "http://127.0.0.1:" + port + "/stream.m4a";
        } catch (Exception e) {
            stopStreamProxy();
            return remoteUrl;
        }
    }

    private void serveProxyClient(Socket sock) {
        try (Socket s = sock;
             InputStream sin = s.getInputStream();
             OutputStream sout = s.getOutputStream()) {
            byte[] reqBuf = new byte[2048];
            int r = sin.read(reqBuf);
            String req = r > 0 ? new String(reqBuf, 0, r) : "";
            long startByte = 0;
            for (String line : req.split("\r\n")) {
                if (line.toLowerCase().startsWith("range: bytes=")) {
                    String rng = line.substring(13).split("-")[0].trim();
                    try { startByte = Long.parseLong(rng); } catch (Exception ignored) {}
                }
            }
            // Wait briefly for initial header/length if just started
            int waits = 0;
            while (proxyActive && proxyDownloadedLen.get() <= startByte && !proxyDone.get() && waits < 80) {
                Thread.sleep(25);
                waits++;
            }
            long total = proxyTotalLen.get();
            StringBuilder hdr = new StringBuilder();
            if (startByte > 0 && total > 0) {
                hdr.append("HTTP/1.1 206 Partial Content\r\n");
                hdr.append("Content-Range: bytes ").append(startByte).append("-").append(total - 1).append("/").append(total).append("\r\n");
                hdr.append("Content-Length: ").append(total - startByte).append("\r\n");
            } else {
                hdr.append("HTTP/1.1 200 OK\r\n");
                if (total > 0) hdr.append("Content-Length: ").append(total).append("\r\n");
            }
            hdr.append("Content-Type: audio/mp4\r\nAccept-Ranges: bytes\r\nConnection: close\r\n\r\n");
            sout.write(hdr.toString().getBytes());
            sout.flush();

            try (RandomAccessFile raf = new RandomAccessFile(proxyCacheFile, "r")) {
                long pos = startByte;
                byte[] buf = new byte[32768];
                while (proxyActive) {
                    long avail = proxyDownloadedLen.get();
                    if (pos < avail) {
                        int toRead = (int) Math.min(buf.length, avail - pos);
                        int read;
                        synchronized (proxyCacheFile) {
                            raf.seek(pos);
                            read = raf.read(buf, 0, toRead);
                        }
                        if (read > 0) {
                            sout.write(buf, 0, read);
                            pos += read;
                        }
                    } else if (proxyDone.get()) {
                        break;
                    } else {
                        Thread.sleep(20);
                    }
                }
                sout.flush();
            }
        } catch (Exception ignored) {}
    }

    private void startNativePlayback(final String streamUrl) {
        lastStreamUrl = streamUrl != null ? streamUrl : "";
        usingNativePlayer = true;
        sNativePlaying = true;
        nativePrepared = false;
        pendingPauseBeforePrepared = false;
        currentIsPlaying = true;
        currentPositionMs = 0;
        currentDurationMs = 0;
        mainHandler.removeCallbacks(progressTicker);
        acquireLocks();
        requestPlaybackAudioFocus();
        updateSessionAndNotification();

        if (mediaPlayer != null) {
            try { mediaPlayer.reset(); } catch (Exception ignored) {}
        } else {
            mediaPlayer = new MediaPlayer();
        }

        try {
            mediaPlayer.setAudioAttributes(
                    new AudioAttributes.Builder()
                            .setUsage(AudioAttributes.USAGE_MEDIA)
                            .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                            .build()
            );
            mediaPlayer.setWakeMode(getApplicationContext(), PowerManager.PARTIAL_WAKE_LOCK);
            final String playSource = startStreamProxy(streamUrl);
            mediaPlayer.setDataSource(playSource);
            mediaPlayer.setOnPreparedListener(mp -> {
                nativePrepared = true;
                currentDurationMs = Math.max(0, mp.getDuration());
                currentPositionMs = 0;
                if (pendingPauseBeforePrepared) {
                    pendingPauseBeforePrepared = false;
                    currentIsPlaying = false;
                    updateSessionAndNotification();
                    MainActivity.dispatchNativePlaybackState(false, 0, currentDurationMs / 1000.0);
                    return;
                }
                currentIsPlaying = true;
                mp.start();
                updateSessionAndNotification();
                MainActivity.dispatchNativePlaybackState(true, 0, currentDurationMs / 1000.0);
                mainHandler.removeCallbacks(progressTicker);
                mainHandler.post(progressTicker);
            });
            mediaPlayer.setOnCompletionListener(mp -> {
                currentIsPlaying = false;
                mainHandler.removeCallbacks(progressTicker);
                if (nextUrl != null && !nextUrl.isEmpty()) {
                    String u = nextUrl;
                    currentTitle = nextTitle.isEmpty() ? currentTitle : nextTitle;
                    currentArtist = nextArtist.isEmpty() ? currentArtist : nextArtist;
                    currentAlbum = nextAlbum;
                    if (!nextImageUrl.isEmpty() && !nextImageUrl.equals(currentImageUrl)) {
                        currentArtBitmap = null;
                        currentImageUrl = nextImageUrl;
                        if (nextImageUrl.startsWith("http")) fetchAlbumArtAsync(nextImageUrl);
                    }
                    nextUrl = "";
                    startNativePlayback(u);
                    MainActivity.dispatchNativeTrackAutoAdvanced(currentTitle, currentArtist, u);
                } else {
                    updateSessionAndNotification();
                    MainActivity.dispatchNativeTrackEnded();
                }
            });
            mediaPlayer.setOnErrorListener((mp, what, extra) -> {
                nativePrepared = false;
                currentIsPlaying = false;
                mainHandler.removeCallbacks(progressTicker);
                MainActivity.dispatchNativePlaybackError();
                return true;
            });
            mediaPlayer.prepareAsync();
        } catch (Exception e) {
            nativePrepared = false;
            currentIsPlaying = false;
            MainActivity.dispatchNativePlaybackError();
        }
    }

    private void toggleNative() {
        if (!usingNativePlayer) return;
        if (!nativePrepared || mediaPlayer == null) {
            if (!lastStreamUrl.isEmpty() && !currentIsPlaying) {
                startNativePlayback(lastStreamUrl);
            } else {
                pendingPauseBeforePrepared = !pendingPauseBeforePrepared;
                currentIsPlaying = !pendingPauseBeforePrepared;
                updateSessionAndNotification();
                MainActivity.dispatchNativePlaybackState(currentIsPlaying, currentPositionMs / 1000.0, currentDurationMs / 1000.0);
            }
            return;
        }
        try {
            if (mediaPlayer.isPlaying()) {
                mediaPlayer.pause();
                currentIsPlaying = false;
                currentPositionMs = mediaPlayer.getCurrentPosition();
                mainHandler.removeCallbacks(progressTicker);
                releaseLocks();
            } else {
                mediaPlayer.start();
                currentIsPlaying = true;
                currentPositionMs = mediaPlayer.getCurrentPosition();
                acquireLocks();
                mainHandler.removeCallbacks(progressTicker);
                mainHandler.post(progressTicker);
            }
            updateSessionAndNotification();
            MainActivity.dispatchNativePlaybackState(currentIsPlaying, currentPositionMs / 1000.0, currentDurationMs / 1000.0);
        } catch (Exception ignored) {}
    }

    private void seekNative(long posMs) {
        if (!usingNativePlayer || !nativePrepared || mediaPlayer == null) return;
        try {
            int clamped = (int) Math.max(0, Math.min(posMs, Math.max(0, currentDurationMs)));
            mediaPlayer.seekTo(clamped);
            currentPositionMs = clamped;
            updateSessionAndNotification();
            MainActivity.dispatchNativeTimeUpdate(clamped / 1000.0, currentDurationMs / 1000.0);
        } catch (Exception ignored) {}
    }

    private void releaseNativePlayer() {
        usingNativePlayer = false;
        nativePrepared = false;
        mainHandler.removeCallbacks(progressTicker);
        if (mediaPlayer != null) {
            try { mediaPlayer.stop(); } catch (Exception ignored) {}
            try { mediaPlayer.release(); } catch (Exception ignored) {}
            mediaPlayer = null;
        }
    }

    private void fetchAlbumArtAsync(final String urlStr) {
        artExecutor.execute(() -> {
            HttpURLConnection conn = null;
            try {
                String targetUrl = urlStr;
                for (int hop = 0; hop < 4; hop++) {
                    URL url = new URL(targetUrl);
                    conn = (HttpURLConnection) url.openConnection();
                    conn.setInstanceFollowRedirects(true);
                    conn.setConnectTimeout(7000);
                    conn.setReadTimeout(7000);
                    conn.setRequestProperty("User-Agent", "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36");
                    conn.setRequestProperty("Accept", "image/jpeg,image/png,image/*,*/*;q=0.8");
                    conn.setDoInput(true);
                    conn.connect();
                    int code = conn.getResponseCode();
                    if (code >= 300 && code < 400) {
                        String loc = conn.getHeaderField("Location");
                        conn.disconnect();
                        if (loc == null || loc.isEmpty()) break;
                        targetUrl = new URL(url, loc).toString();
                        continue;
                    }
                    break;
                }
                if (conn != null) {
                    try (InputStream is = conn.getInputStream()) {
                        Bitmap raw = BitmapFactory.decodeStream(is);
                        if (raw != null && urlStr.equals(currentImageUrl)) {
                            Bitmap scaled = scaleBitmapIfNeeded(raw, 512);
                            if (scaled != raw) raw.recycle();
                            mainHandler.post(() -> {
                                if (urlStr.equals(currentImageUrl)) {
                                    currentArtBitmap = scaled;
                                    updateSessionAndNotification();
                                }
                            });
                        }
                    }
                }
            } catch (Exception ignored) {
            } finally {
                if (conn != null) {
                    try { conn.disconnect(); } catch (Exception ignored) {}
                }
            }
        });
    }

    private Bitmap scaleBitmapIfNeeded(Bitmap src, int maxDim) {
        int w = src.getWidth();
        int h = src.getHeight();
        if (w <= maxDim && h <= maxDim) return src;
        float ratio = Math.min((float) maxDim / w, (float) maxDim / h);
        return Bitmap.createScaledBitmap(src, Math.max(1, Math.round(w * ratio)), Math.max(1, Math.round(h * ratio)), true);
    }

    private void updatePlaybackStateOnly() {
        if (mediaSession == null) return;
        int state = currentIsPlaying ? PlaybackState.STATE_PLAYING : PlaybackState.STATE_PAUSED;
        long actions = PlaybackState.ACTION_PLAY |
                PlaybackState.ACTION_PAUSE |
                PlaybackState.ACTION_PLAY_PAUSE |
                PlaybackState.ACTION_SKIP_TO_NEXT |
                PlaybackState.ACTION_SKIP_TO_PREVIOUS |
                PlaybackState.ACTION_SEEK_TO;
        PlaybackState pbState = new PlaybackState.Builder()
                .setActions(actions)
                .setState(state, currentPositionMs, currentIsPlaying ? 1.0f : 0.0f)
                .build();
        mediaSession.setPlaybackState(pbState);
    }

    private void updateSessionAndNotification() {
        MediaMetadata.Builder metaBuilder = new MediaMetadata.Builder()
                .putString(MediaMetadata.METADATA_KEY_TITLE, currentTitle)
                .putString(MediaMetadata.METADATA_KEY_ARTIST, currentArtist)
                .putString(MediaMetadata.METADATA_KEY_ALBUM, currentAlbum)
                .putLong(MediaMetadata.METADATA_KEY_DURATION, currentDurationMs);
        if (currentArtBitmap != null && !currentArtBitmap.isRecycled()) {
            metaBuilder.putBitmap(MediaMetadata.METADATA_KEY_ALBUM_ART, currentArtBitmap);
            metaBuilder.putBitmap(MediaMetadata.METADATA_KEY_ART, currentArtBitmap);
            metaBuilder.putBitmap(MediaMetadata.METADATA_KEY_DISPLAY_ICON, currentArtBitmap);
        }
        mediaSession.setMetadata(metaBuilder.build());

        int state = currentIsPlaying ? PlaybackState.STATE_PLAYING : PlaybackState.STATE_PAUSED;
        long actions = PlaybackState.ACTION_PLAY |
                PlaybackState.ACTION_PAUSE |
                PlaybackState.ACTION_PLAY_PAUSE |
                PlaybackState.ACTION_SKIP_TO_NEXT |
                PlaybackState.ACTION_SKIP_TO_PREVIOUS |
                PlaybackState.ACTION_SEEK_TO;
        PlaybackState pbState = new PlaybackState.Builder()
                .setActions(actions)
                .setState(state, currentPositionMs, currentIsPlaying ? 1.0f : 0.0f)
                .build();
        mediaSession.setPlaybackState(pbState);

        String sig = currentTitle + "|" + currentArtist + "|" + currentAlbum + "|" + currentIsPlaying + "|" + currentDurationMs + "|" + (currentArtBitmap != null ? currentImageUrl : "none");
        if (!sig.equals(lastNotifSignature) || !isForegroundStarted) {
            lastNotifSignature = sig;
            Notification notification = buildMediaNotification();
            if (!isForegroundStarted) {
                isForegroundStarted = true;
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK);
                } else {
                    startForeground(NOTIFICATION_ID, notification);
                }
            } else if (notificationManager != null) {
                notificationManager.notify(NOTIFICATION_ID, notification);
            }
        }
    }

    private Notification buildMediaNotification() {
        Intent openIntent = new Intent(this, MainActivity.class);
        openIntent.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent contentIntent = PendingIntent.getActivity(
                this, 0, openIntent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );

        PendingIntent prevIntent = servicePendingIntent(ACTION_PREV, 1);
        PendingIntent playPauseIntent = servicePendingIntent(ACTION_PLAY_PAUSE, 2);
        PendingIntent nextIntent = servicePendingIntent(ACTION_NEXT, 3);

        int playPauseIcon = currentIsPlaying
                ? android.R.drawable.ic_media_pause
                : android.R.drawable.ic_media_play;
        String playPauseLabel = currentIsPlaying ? "Pause" : "Play";

        Notification.Builder builder = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? new Notification.Builder(this, CHANNEL_ID)
                : new Notification.Builder(this);

        builder.setSmallIcon(android.R.drawable.ic_media_play)
                .setContentTitle(currentTitle)
                .setContentText(currentArtist)
                .setSubText(currentAlbum.isEmpty() ? "VibeTunes" : currentAlbum)
                .setContentIntent(contentIntent)
                .setOngoing(true)
                .setAutoCancel(false)
                .setOnlyAlertOnce(true)
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .addAction(new Notification.Action.Builder(android.R.drawable.ic_media_previous, "Previous", prevIntent).build())
                .addAction(new Notification.Action.Builder(playPauseIcon, playPauseLabel, playPauseIntent).build())
                .addAction(new Notification.Action.Builder(android.R.drawable.ic_media_next, "Next", nextIntent).build())
                .setStyle(new Notification.MediaStyle()
                        .setMediaSession(mediaSession.getSessionToken())
                        .setShowActionsInCompactView(0, 1, 2));

        if (currentArtBitmap != null && !currentArtBitmap.isRecycled()) {
            builder.setLargeIcon(currentArtBitmap);
        }

        Notification n = builder.build();
        n.flags |= Notification.FLAG_ONGOING_EVENT | Notification.FLAG_NO_CLEAR;
        return n;
    }

    private PendingIntent servicePendingIntent(String action, int reqCode) {
        Intent intent = new Intent(this, MediaPlaybackService.class);
        intent.setAction(action);
        return PendingIntent.getService(
                this, reqCode, intent,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE
        );
    }

    private void createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && notificationManager != null) {
            NotificationChannel channel = new NotificationChannel(
                    CHANNEL_ID,
                    "VibeTunes Media Playback",
                    NotificationManager.IMPORTANCE_LOW
            );
            channel.setDescription("Persistent playback controls on notification bar and lock screen");
            channel.setShowBadge(false);
            channel.setLockscreenVisibility(Notification.VISIBILITY_PUBLIC);
            notificationManager.createNotificationChannel(channel);
        }
    }

    private void acquireLocks() {
        if (wakeLock != null && !wakeLock.isHeld()) {
            try { wakeLock.acquire(4 * 60 * 60 * 1000L); } catch (Exception ignored) {}
        }
        if (wifiLock != null && !wifiLock.isHeld()) {
            try { wifiLock.acquire(); } catch (Exception ignored) {}
        }
    }

    private void releaseLocks() {
        if (wakeLock != null && wakeLock.isHeld()) {
            try { wakeLock.release(); } catch (Exception ignored) {}
        }
        if (wifiLock != null && wifiLock.isHeld()) {
            try { wifiLock.release(); } catch (Exception ignored) {}
        }
    }

    @Override
    public void onTaskRemoved(Intent rootIntent) {
        mainHandler.removeCallbacks(progressTicker);
        currentIsPlaying = false;
        releaseNativePlayer();
        releaseLocks();
        if (mediaSession != null) {
            try { mediaSession.setActive(false); } catch (Exception ignored) {}
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
            stopForeground(Service.STOP_FOREGROUND_REMOVE);
        } else {
            stopForeground(true);
        }
        if (notificationManager != null) {
            notificationManager.cancel(NOTIFICATION_ID);
        }
        isForegroundStarted = false;
        stopSelf();
        super.onTaskRemoved(rootIntent);
    }

    @Override
    public void onDestroy() {
        mainHandler.removeCallbacks(progressTicker);
        sNativePlaying = false;
        abandonPlaybackAudioFocus();
        if (noisyReceiverRegistered) {
            try { unregisterReceiver(noisyAudioReceiver); } catch (Exception ignored) {}
            noisyReceiverRegistered = false;
        }
        stopStreamProxy();
        releaseNativePlayer();
        releaseLocks();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.N) {
            stopForeground(Service.STOP_FOREGROUND_REMOVE);
        } else {
            stopForeground(true);
        }
        if (notificationManager != null) {
            notificationManager.cancel(NOTIFICATION_ID);
        }
        if (mediaSession != null) {
            mediaSession.setActive(false);
            mediaSession.release();
        }
        artExecutor.shutdownNow();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
