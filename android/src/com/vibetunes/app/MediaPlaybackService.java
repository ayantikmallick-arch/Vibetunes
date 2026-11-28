package com.vibetunes.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.media.AudioAttributes;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.media.MediaMetadata;
import android.media.session.MediaSession;
import android.media.session.PlaybackState;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;

import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MediaPlaybackService extends Service {

    public static final String CHANNEL_ID = "vibetunes_media_channel";
    public static final int NOTIFICATION_ID = 4041;

    public static final String ACTION_UPDATE = "com.vibetunes.app.ACTION_UPDATE";
    public static final String ACTION_PLAY_PAUSE = "com.vibetunes.app.ACTION_PLAY_PAUSE";
    public static final String ACTION_NEXT = "com.vibetunes.app.ACTION_NEXT";
    public static final String ACTION_PREV = "com.vibetunes.app.ACTION_PREV";
    public static final String ACTION_STOP = "com.vibetunes.app.ACTION_STOP";

    private MediaSession mediaSession;
    private PowerManager.WakeLock wakeLock;
    private WifiManager.WifiLock wifiLock;
    private AudioManager audioManager;
    private AudioFocusRequest audioFocusRequest;
    private NotificationManager notificationManager;
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final ExecutorService artExecutor = Executors.newSingleThreadExecutor();

    private String currentTitle = "VibeTunes";
    private String currentArtist = "Streaming Music";
    private String currentAlbum = "";
    private String currentImageUrl = "";
    private Bitmap currentArtBitmap = null;
    private boolean currentIsPlaying = false;
    private long currentDurationMs = 0;
    private long currentPositionMs = 0;

    private final AudioManager.OnAudioFocusChangeListener audioFocusListener = focusChange -> {
        if (focusChange == AudioManager.AUDIOFOCUS_LOSS) {
            if (currentIsPlaying) {
                MainActivity.dispatchMediaAction("togglePlayPause");
            }
        }
        // Keep playing through brief transient ducking / notifications so songs don't cut out
    };

    @Override
    public void onCreate() {
        super.onCreate();
        notificationManager = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        audioManager = (AudioManager) getSystemService(Context.AUDIO_SERVICE);
        createNotificationChannel();

        mediaSession = new MediaSession(this, "VibeTunesMediaSession");
        mediaSession.setFlags(
                MediaSession.FLAG_HANDLES_MEDIA_BUTTONS |
                MediaSession.FLAG_HANDLES_TRANSPORT_CONTROLS
        );
        mediaSession.setCallback(new MediaSession.Callback() {
            @Override
            public void onPlay() {
                MainActivity.dispatchMediaAction("togglePlayPause");
            }

            @Override
            public void onPause() {
                MainActivity.dispatchMediaAction("togglePlayPause");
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
                MainActivity.dispatchMediaSeek(pos);
            }
        });
        mediaSession.setActive(true);

        PowerManager pm = (PowerManager) getSystemService(Context.POWER_SERVICE);
        if (pm != null) {
            wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "VibeTunes::MediaServiceWakeLock");
        }
        WifiManager wm = (WifiManager) getApplicationContext().getSystemService(Context.WIFI_SERVICE);
        if (wm != null) {
            int lockMode = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q
                    ? WifiManager.WIFI_MODE_FULL_LOW_LATENCY
                    : WifiManager.WIFI_MODE_FULL_HIGH_PERF;
            wifiLock = wm.createWifiLock(lockMode, "VibeTunes::MediaWifiLock");
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent == null) {
            return START_STICKY;
        }
        String action = intent.getAction();
        if (ACTION_STOP.equals(action)) {
            releaseLocksAndFocus();
            stopForeground(true);
            stopSelf();
            return START_NOT_STICKY;
        } else if (ACTION_PLAY_PAUSE.equals(action)) {
            MainActivity.dispatchMediaAction("togglePlayPause");
            return START_STICKY;
        } else if (ACTION_NEXT.equals(action)) {
            MainActivity.dispatchMediaAction("next");
            return START_STICKY;
        } else if (ACTION_PREV.equals(action)) {
            MainActivity.dispatchMediaAction("prev");
            return START_STICKY;
        }

        // ACTION_UPDATE
        String t = intent.getStringExtra("title");
        String a = intent.getStringExtra("artist");
        String al = intent.getStringExtra("album");
        String img = intent.getStringExtra("imageUrl");
        boolean playing = intent.getBooleanExtra("isPlaying", false);
        long dur = intent.getLongExtra("durationMs", 0);
        long pos = intent.getLongExtra("positionMs", 0);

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
        currentIsPlaying = playing;
        if (dur > 0) currentDurationMs = dur;
        if (pos >= 0) currentPositionMs = pos;

        String cleanImg = img != null ? img.trim() : "";
        boolean imageChanged = !cleanImg.isEmpty() && !cleanImg.equals(currentImageUrl);
        if (imageChanged || (trackChanged && cleanImg.isEmpty())) {
            // Clear stale artwork immediately so the old song's image never sticks
            currentArtBitmap = null;
            currentImageUrl = cleanImg;
        }

        if (currentIsPlaying) {
            acquireLocksAndFocus();
        } else {
            releaseLocksOnly();
        }

        updateSessionAndNotification();

        if (imageChanged && cleanImg.startsWith("http")) {
            fetchAlbumArtAsync(cleanImg);
        }

        return START_STICKY;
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
                            if (scaled != raw) {
                                raw.recycle();
                            }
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

        Notification notification = buildMediaNotification();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK);
        } else {
            startForeground(NOTIFICATION_ID, notification);
        }
        if (notificationManager != null) {
            notificationManager.notify(NOTIFICATION_ID, notification);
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

    private void acquireLocksAndFocus() {
        if (wakeLock != null && !wakeLock.isHeld()) {
            try { wakeLock.acquire(4 * 60 * 60 * 1000L); } catch (Exception ignored) {}
        }
        if (wifiLock != null && !wifiLock.isHeld()) {
            try { wifiLock.acquire(); } catch (Exception ignored) {}
        }
        if (audioManager != null) {
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    if (audioFocusRequest == null) {
                        AudioAttributes attrs = new AudioAttributes.Builder()
                                .setUsage(AudioAttributes.USAGE_MEDIA)
                                .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                                .build();
                        audioFocusRequest = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                                .setAudioAttributes(attrs)
                                .setAcceptsDelayedFocusGain(true)
                                .setOnAudioFocusChangeListener(audioFocusListener)
                                .build();
                    }
                    audioManager.requestAudioFocus(audioFocusRequest);
                } else {
                    audioManager.requestAudioFocus(audioFocusListener, AudioManager.STREAM_MUSIC, AudioManager.AUDIOFOCUS_GAIN);
                }
            } catch (Exception ignored) {}
        }
    }

    private void releaseLocksOnly() {
        if (wakeLock != null && wakeLock.isHeld()) {
            try { wakeLock.release(); } catch (Exception ignored) {}
        }
        if (wifiLock != null && wifiLock.isHeld()) {
            try { wifiLock.release(); } catch (Exception ignored) {}
        }
    }

    private void releaseLocksAndFocus() {
        releaseLocksOnly();
        if (audioManager != null) {
            try {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && audioFocusRequest != null) {
                    audioManager.abandonAudioFocusRequest(audioFocusRequest);
                } else {
                    audioManager.abandonAudioFocus(audioFocusListener);
                }
            } catch (Exception ignored) {}
        }
    }

    @Override
    public void onDestroy() {
        releaseLocksAndFocus();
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
