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
import android.media.MediaDataSource;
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
import java.io.IOException;
import java.io.InputStream;
import java.io.RandomAccessFile;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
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

    private int progressTickCount = 0;
    private final Runnable progressTicker = new Runnable() {
        @Override
        public void run() {
            if (usingNativePlayer && nativePrepared && mediaPlayer != null && currentIsPlaying) {
                try {
                    long pos = mediaPlayer.getCurrentPosition();
                    long dur = mediaPlayer.getDuration();
                    currentPositionMs = pos;
                    if (dur > 0) currentDurationMs = dur;
                    if (++progressTickCount % 10 == 0) {
                        updatePlaybackStateOnly();
                    }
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
        try { Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO); } catch (Exception ignored) {}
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
            abandonPlaybackAudioFocus();
            return START_STICKY;
        } else if (ACTION_PRELOAD_NEXT.equals(action)) {
            nextUrl = intent.getStringExtra("url") != null ? intent.getStringExtra("url") : "";
            nextTitle = intent.getStringExtra("title") != null ? intent.getStringExtra("title") : "";
            nextArtist = intent.getStringExtra("artist") != null ? intent.getStringExtra("artist") : "";
            nextAlbum = intent.getStringExtra("album") != null ? intent.getStringExtra("album") : "";
            nextImageUrl = intent.getStringExtra("imageUrl") != null ? intent.getStringExtra("imageUrl") : "";
            if (!nextUrl.isEmpty()) {
                preloadStreamAsync(nextUrl);
            } else {
                CachedTrackStream pre = preloadedStream;
                preloadedStream = null;
                if (pre != null) pre.cancel();
            }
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
            if (currentIsPlaying) {
                acquireLocks();
            } else {
                releaseLocks();
            }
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

    private final AtomicLong playbackGen = new AtomicLong(0);
    private final ExecutorService prepExecutor = Executors.newSingleThreadExecutor();
    private volatile CachedTrackStream activeStream = null;
    private volatile CachedTrackStream preloadedStream = null;

    private static class CachedTrackStream {
        final String url;
        final File cacheFile;
        final Object lock = new Object();
        final ConcurrentHashMap<Long, byte[]> tailCache = new ConcurrentHashMap<>();
        // In-memory RAM buffer (up to 24 MB) so background app switches never suffer disk/cgroup I/O stutters
        private static final int MAX_RAM_BYTES = 24 * 1024 * 1024;
        volatile byte[] ramBuf = new byte[2 * 1024 * 1024];
        volatile int ramLen = 0;
        volatile boolean useFileFallback = false;
        volatile long totalLength = -1;
        volatile long downloadedBytes = 0;
        volatile boolean headersReady = false;
        volatile boolean completed = false;
        volatile boolean failed = false;
        volatile boolean cancelled = false;
        private Thread dlThread;

        CachedTrackStream(String url, File cacheFile) {
            this.url = url;
            this.cacheFile = cacheFile;
        }

        void appendBytes(byte[] src, int len) {
            if (!useFileFallback) {
                if (ramLen + len <= MAX_RAM_BYTES) {
                    if (ramLen + len > ramBuf.length) {
                        int newCap = Math.min(MAX_RAM_BYTES, Math.max(ramBuf.length * 2, ramLen + len));
                        byte[] next = new byte[newCap];
                        System.arraycopy(ramBuf, 0, next, 0, ramLen);
                        ramBuf = next;
                    }
                    System.arraycopy(src, 0, ramBuf, ramLen, len);
                    ramLen += len;
                } else {
                    useFileFallback = true;
                }
            }
            downloadedBytes += len;
        }

        void start() {
            if (dlThread != null) return;
            dlThread = new Thread(this::downloadLoop, "VT-StreamDL");
            dlThread.setPriority(Thread.NORM_PRIORITY - 1);
            dlThread.start();
        }

        void cancel() {
            cancelled = true;
            synchronized (lock) {
                lock.notifyAll();
            }
            if (cacheFile != null && cacheFile.exists()) {
                try { cacheFile.delete(); } catch (Exception ignored) {}
            }
        }

        private HttpURLConnection openFollowRedirects(String target, long rangeStart, long rangeEnd) throws IOException {
            String cur = target;
            for (int hop = 0; hop < 5; hop++) {
                HttpURLConnection conn = (HttpURLConnection) new URL(cur).openConnection();
                conn.setInstanceFollowRedirects(false);
                conn.setConnectTimeout(10000);
                conn.setReadTimeout(15000);
                conn.setRequestProperty("User-Agent", "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36");
                conn.setRequestProperty("Accept-Encoding", "identity");
                if (rangeStart >= 0) {
                    String rng = "bytes=" + rangeStart + "-" + (rangeEnd >= rangeStart ? String.valueOf(rangeEnd) : "");
                    conn.setRequestProperty("Range", rng);
                }
                conn.connect();
                int code = conn.getResponseCode();
                if (code >= 300 && code < 400) {
                    String loc = conn.getHeaderField("Location");
                    conn.disconnect();
                    if (loc == null || loc.isEmpty()) break;
                    cur = new URL(new URL(cur), loc).toString();
                    continue;
                }
                return conn;
            }
            throw new IOException("Too many redirects");
        }

        private void downloadLoop() {
            try { Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO); } catch (Exception ignored) {}
            RandomAccessFile raf = null;
            try {
                if (cacheFile.exists()) cacheFile.delete();
                raf = new RandomAccessFile(cacheFile, "rw");
                int retries = 0;
                while (!cancelled && !completed && retries <= 6) {
                    HttpURLConnection conn = null;
                    try {
                        long resumeFrom = downloadedBytes;
                        conn = openFollowRedirects(url, resumeFrom > 0 ? resumeFrom : -1, -1);
                        int code = conn.getResponseCode();
                        if (code >= 400) {
                            if (resumeFrom > 0 && code == 416) {
                                completed = true;
                                break;
                            }
                            throw new IOException("HTTP " + code);
                        }
                        if (resumeFrom > 0 && code == 200) {
                            // Server ignored Range header; restart from 0 cleanly
                            downloadedBytes = 0;
                            raf.seek(0);
                        }
                        if (totalLength < 0) {
                            long cl = conn.getContentLengthLong();
                            String cr = conn.getHeaderField("Content-Range");
                            if (cr != null && cr.contains("/")) {
                                try {
                                    long parsed = Long.parseLong(cr.substring(cr.lastIndexOf('/') + 1).trim());
                                    if (parsed > 0) totalLength = parsed;
                                } catch (Exception ignored) {}
                            }
                            if (totalLength < 0 && cl > 0) {
                                totalLength = resumeFrom > 0 && code == 206 ? resumeFrom + cl : cl;
                            }
                        }
                        headersReady = true;
                        synchronized (lock) { lock.notifyAll(); }

                        try (InputStream is = conn.getInputStream()) {
                            byte[] buf = new byte[65536];
                            int n;
                            while (!cancelled && (n = is.read(buf)) != -1) {
                                raf.write(buf, 0, n);
                                appendBytes(buf, n);
                                synchronized (lock) { lock.notifyAll(); }
                            }
                        }
                        if (cancelled) break;
                        if (totalLength > 0 && downloadedBytes < totalLength) {
                            retries++;
                            try { Thread.sleep(150L * retries); } catch (InterruptedException ignored) {}
                            continue;
                        }
                        if (totalLength < 0 && downloadedBytes > 0) {
                            totalLength = downloadedBytes;
                        }
                        completed = true;
                    } catch (Exception e) {
                        retries++;
                        if (retries > 6 || cancelled) {
                            failed = true;
                            headersReady = true;
                            synchronized (lock) { lock.notifyAll(); }
                            break;
                        }
                        try { Thread.sleep(Math.min(1200L, 180L * retries)); } catch (InterruptedException ignored) {}
                    } finally {
                        if (conn != null) {
                            try { conn.disconnect(); } catch (Exception ignored) {}
                        }
                    }
                }
            } catch (Exception e) {
                failed = true;
            } finally {
                headersReady = true;
                synchronized (lock) { lock.notifyAll(); }
                if (raf != null) {
                    try { raf.close(); } catch (Exception ignored) {}
                }
            }
        }

        byte[] fetchTailChunk(long chunkBase) {
            byte[] existing = tailCache.get(chunkBase);
            if (existing != null) return existing;
            if (totalLength <= 0 || chunkBase >= totalLength) return null;
            HttpURLConnection conn = null;
            try {
                long end = Math.min(totalLength - 1, chunkBase + 131071L);
                conn = openFollowRedirects(url, chunkBase, end);
                int code = conn.getResponseCode();
                if (code == 206 || code == 200) {
                    try (InputStream is = conn.getInputStream()) {
                        int expected = (int) (end - chunkBase + 1);
                        byte[] out = new byte[expected];
                        int off = 0;
                        while (off < expected) {
                            int r = is.read(out, off, expected - off);
                            if (r <= 0) break;
                            off += r;
                        }
                        if (off > 0) {
                            if (off < expected) {
                                byte[] trimmed = new byte[off];
                                System.arraycopy(out, 0, trimmed, 0, off);
                                out = trimmed;
                            }
                            tailCache.put(chunkBase, out);
                            return out;
                        }
                    }
                }
            } catch (Exception ignored) {
            } finally {
                if (conn != null) {
                    try { conn.disconnect(); } catch (Exception ignored) {}
                }
            }
            return null;
        }
    }

    private static class BufferedMediaDataSource extends MediaDataSource {
        private final CachedTrackStream stream;
        private RandomAccessFile readRaf;
        private FileChannel channel;

        BufferedMediaDataSource(CachedTrackStream stream) {
            this.stream = stream;
        }

        private synchronized FileChannel getChannel() throws IOException {
            if (channel == null) {
                readRaf = new RandomAccessFile(stream.cacheFile, "r");
                channel = readRaf.getChannel();
            }
            return channel;
        }

        @Override
        public long getSize() {
            long deadline = System.currentTimeMillis() + 8000L;
            synchronized (stream.lock) {
                while (!stream.headersReady && !stream.failed && !stream.cancelled && System.currentTimeMillis() < deadline) {
                    try { stream.lock.wait(100); } catch (InterruptedException ignored) { break; }
                }
            }
            return stream.totalLength > 0 ? stream.totalLength : -1;
        }

        @Override
        public int readAt(long position, byte[] buffer, int offset, int size) throws IOException {
            if (size <= 0) return 0;
            if (stream.cancelled) return -1;
            long total = stream.totalLength;
            if (total > 0 && position >= total) return -1;

            // Fast path: if MediaExtractor seeks far ahead (e.g. moov atom at end of MP4), serve via Range chunk
            if (position >= stream.downloadedBytes && total > 0 && (position - stream.downloadedBytes) > 196608L && !stream.completed) {
                long chunkBase = (position / 131072L) * 131072L;
                byte[] chunk = stream.fetchTailChunk(chunkBase);
                if (chunk != null) {
                    int chunkOff = (int) (position - chunkBase);
                    if (chunkOff >= 0 && chunkOff < chunk.length) {
                        int n = Math.min(size, chunk.length - chunkOff);
                        System.arraycopy(chunk, chunkOff, buffer, offset, n);
                        return n;
                    }
                }
            }

            long deadline = System.currentTimeMillis() + 25000L;
            synchronized (stream.lock) {
                while (!stream.cancelled && stream.downloadedBytes <= position && !stream.completed && !stream.failed) {
                    if (System.currentTimeMillis() >= deadline) break;
                    try { stream.lock.wait(100); } catch (InterruptedException ignored) { break; }
                }
            }

            long avail = stream.downloadedBytes;
            if (avail <= position) {
                return -1;
            }
            int toRead = (int) Math.min(size, avail - position);
            // Zero-disk-I/O RAM fast path
            if (!stream.useFileFallback && position + toRead <= stream.ramLen) {
                System.arraycopy(stream.ramBuf, (int) position, buffer, offset, toRead);
                return toRead;
            }
            ByteBuffer bb = ByteBuffer.wrap(buffer, offset, toRead);
            int totalRead = 0;
            FileChannel ch = getChannel();
            while (totalRead < toRead) {
                int r = ch.read(bb, position + totalRead);
                if (r <= 0) break;
                totalRead += r;
            }
            return totalRead > 0 ? totalRead : -1;
        }

        @Override
        public void close() {
            synchronized (this) {
                if (channel != null) {
                    try { channel.close(); } catch (Exception ignored) {}
                    channel = null;
                }
                if (readRaf != null) {
                    try { readRaf.close(); } catch (Exception ignored) {}
                    readRaf = null;
                }
            }
        }
    }

    private void preloadStreamAsync(final String url) {
        if (url == null || !url.startsWith("http") || url.contains(".m3u8")) return;
        CachedTrackStream curPre = preloadedStream;
        if (curPre != null && url.equals(curPre.url) && !curPre.failed && !curPre.cancelled) {
            return;
        }
        if (curPre != null) {
            curPre.cancel();
            preloadedStream = null;
        }
        CachedTrackStream next = new CachedTrackStream(url, new File(getCacheDir(), "vt_pre_" + System.nanoTime() + ".m4a"));
        preloadedStream = next;
        next.start();
    }

    private void stopActiveAndPreloadedStreams() {
        CachedTrackStream cur = activeStream;
        activeStream = null;
        if (cur != null) cur.cancel();
        CachedTrackStream pre = preloadedStream;
        preloadedStream = null;
        if (pre != null) pre.cancel();
    }

    private void startNativePlayback(final String streamUrl) {
        startNativePlaybackWithRetry(streamUrl, false);
    }

    private void startNativePlaybackWithRetry(final String streamUrl, final boolean isQualityFallback) {
        final long gen = playbackGen.incrementAndGet();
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

        prepExecutor.execute(() -> {
            if (playbackGen.get() != gen) return;
            File completedFile = null;
            boolean isHls = streamUrl == null || !streamUrl.startsWith("http") || streamUrl.contains(".m3u8");
            if (!isHls) {
                CachedTrackStream pre = preloadedStream;
                if (pre != null && streamUrl.equals(pre.url) && pre.completed && !pre.failed && !pre.cancelled && pre.cacheFile != null && pre.cacheFile.exists()) {
                    completedFile = pre.cacheFile;
                    preloadedStream = null;
                }
            }
            stopActiveAndPreloadedStreams();
            final File finalPreloadedFile = completedFile;

            mainHandler.post(() -> {
                if (playbackGen.get() != gen) {
                    return;
                }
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
                    if (finalPreloadedFile != null) {
                        try (java.io.FileInputStream fis = new java.io.FileInputStream(finalPreloadedFile)) {
                            mediaPlayer.setDataSource(fis.getFD());
                        }
                    } else {
                        mediaPlayer.setDataSource(streamUrl);
                    }
                    mediaPlayer.setOnPreparedListener(mp -> {
                        if (playbackGen.get() != gen) return;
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
                        if (playbackGen.get() != gen) return;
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
                            startNativePlaybackWithRetry(u, false);
                            MainActivity.dispatchNativeTrackAutoAdvanced(currentTitle, currentArtist, u);
                        } else {
                            updateSessionAndNotification();
                            MainActivity.dispatchNativeTrackEnded();
                        }
                    });
                    mediaPlayer.setOnErrorListener((mp, what, extra) -> {
                        if (playbackGen.get() != gen) return true;
                        if (!isQualityFallback && streamUrl != null && streamUrl.contains("_320.mp4")) {
                            startNativePlaybackWithRetry(streamUrl.replace("_320.mp4", "_160.mp4"), true);
                            return true;
                        }
                        nativePrepared = false;
                        currentIsPlaying = false;
                        mainHandler.removeCallbacks(progressTicker);
                        MainActivity.dispatchNativePlaybackError();
                        return true;
                    });
                    mediaPlayer.prepareAsync();
                } catch (Exception e) {
                    if (!isQualityFallback && streamUrl != null && streamUrl.contains("_320.mp4")) {
                        startNativePlaybackWithRetry(streamUrl.replace("_320.mp4", "_160.mp4"), true);
                        return;
                    }
                    nativePrepared = false;
                    currentIsPlaying = false;
                    MainActivity.dispatchNativePlaybackError();
                }
            });
        });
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
        playbackGen.incrementAndGet();
        usingNativePlayer = false;
        sNativePlaying = false;
        nativePrepared = false;
        mainHandler.removeCallbacks(progressTicker);
        if (mediaPlayer != null) {
            try { mediaPlayer.stop(); } catch (Exception ignored) {}
            try { mediaPlayer.release(); } catch (Exception ignored) {}
            mediaPlayer = null;
        }
        CachedTrackStream cur = activeStream;
        activeStream = null;
        if (cur != null) cur.cancel();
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
            isForegroundStarted = true;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK);
            } else {
                startForeground(NOTIFICATION_ID, notification);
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

    private void persistNativePositionForResume() {
        try {
            if (!usingNativePlayer || currentPositionMs <= 1000) return;
            android.content.SharedPreferences prefs = getSharedPreferences("vibetunes_prefs", MODE_PRIVATE);
            String raw = prefs.getString("vt_resume_state_v1", "");
            if (raw == null || raw.isEmpty()) return;
            org.json.JSONObject obj = new org.json.JSONObject(raw);
            obj.put("time", currentPositionMs / 1000.0);
            obj.put("updatedAt", System.currentTimeMillis());
            prefs.edit().putString("vt_resume_state_v1", obj.toString()).commit();
        } catch (Exception ignored) {}
    }

    @Override
    public void onTaskRemoved(Intent rootIntent) {
        persistNativePositionForResume();
        // If playback is active or paused with a loaded track (e.g., paused for background sound), keep service & notification alive
        if ((usingNativePlayer || currentIsPlaying) && ((!lastStreamUrl.isEmpty()) || (!currentTitle.isEmpty())) && MainActivity.isBackgroundPlayAllowed(this)) {
            updateSessionAndNotification();
            super.onTaskRemoved(rootIntent);
            return;
        }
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
        stopActiveAndPreloadedStreams();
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
        prepExecutor.shutdownNow();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
