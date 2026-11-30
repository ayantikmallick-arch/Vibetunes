package com.vibetunes.app;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.widget.Toast;

public class AndroidBridge {
    private Activity mActivity;
    private PowerManager.WakeLock mWakeLock;
    private Handler mHandler;

    public AndroidBridge(Activity activity) {
        this.mActivity = activity;
        this.mHandler = new Handler(Looper.getMainLooper());
    }

    @JavascriptInterface
    public void showToast(String message) {
        mHandler.post(new ToastTask(mActivity, message));
    }

    @JavascriptInterface
    public void setKeepScreenOn(boolean keepOn) {
        mHandler.post(new ScreenTask(mActivity, keepOn));
    }

    @JavascriptInterface
    public void acquireWakeLock() {
        try {
            if (mWakeLock == null) {
                PowerManager pm = (PowerManager) mActivity.getSystemService(Context.POWER_SERVICE);
                mWakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "VibeTunes:AudioLock");
            }
            if (!mWakeLock.isHeld()) {
                mWakeLock.acquire(180 * 60 * 1000L);
            }
        } catch (Exception ignored) {}
    }

    @JavascriptInterface
    public void releaseWakeLock() {
        try {
            if (mWakeLock != null && mWakeLock.isHeld()) {
                mWakeLock.release();
            }
        } catch (Exception ignored) {}
    }

    @JavascriptInterface
    public void openInAppAuth(String url) {
        if (mActivity instanceof MainActivity && url != null && !url.isEmpty()) {
            ((MainActivity) mActivity).openInAppAuthDialog(url);
        }
    }

    @JavascriptInterface
    public void openExternalUrl(String url) {
        if (mActivity instanceof MainActivity && url != null && (url.contains("/apk-google-auth") || url.contains("/apk-phone-auth"))) {
            ((MainActivity) mActivity).openInAppAuthDialog(url);
            return;
        }
        try {
            Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
            mActivity.startActivity(intent);
        } catch (Exception ignored) {}
    }

    @JavascriptInterface
    public void shareTrack(String title, String url) {
        try {
            Intent sendIntent = new Intent();
            sendIntent.setAction(Intent.ACTION_SEND);
            sendIntent.putExtra(Intent.EXTRA_TEXT, "Listening to \"" + title + "\" on VibeTunes!\n" + url);
            sendIntent.setType("text/plain");
            Intent shareIntent = Intent.createChooser(sendIntent, "Share Track");
            mActivity.startActivity(shareIntent);
        } catch (Exception ignored) {}
    }

    @JavascriptInterface
    public String getPlatform() {
        return "android";
    }

    @JavascriptInterface
    public String getAppVersion() {
        try {
            return mActivity.getPackageManager().getPackageInfo(mActivity.getPackageName(), 0).versionName;
        } catch (Exception e) {
            return "1.1.0";
        }
    }

    @JavascriptInterface
    public boolean isBackgroundPlayAllowed() {
        return MainActivity.isBackgroundPlayAllowed(mActivity);
    }

    @JavascriptInterface
    public void requestBackgroundPlayPermission() {
        mHandler.post(() -> {
            if (mActivity instanceof MainActivity) {
                ((MainActivity) mActivity).promptBackgroundPlayPermission(true);
            }
        });
    }

    @JavascriptInterface
    public void playNativeAudio(String url, String title, String artist, String album, String imageUrl) {
        try {
            Intent intent = new Intent(mActivity, MediaPlaybackService.class);
            intent.setAction(MediaPlaybackService.ACTION_PLAY_URL);
            intent.putExtra("url", url != null ? url : "");
            intent.putExtra("title", title != null ? title : "VibeTunes");
            intent.putExtra("artist", artist != null ? artist : "Artist");
            intent.putExtra("album", album != null ? album : "");
            intent.putExtra("imageUrl", imageUrl != null ? imageUrl : "");
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                mActivity.startForegroundService(intent);
            } else {
                mActivity.startService(intent);
            }
        } catch (Exception ignored) {}
    }

    @JavascriptInterface
    public void preloadNextNativeTrack(String url, String title, String artist, String album, String imageUrl) {
        try {
            Intent intent = new Intent(mActivity, MediaPlaybackService.class);
            intent.setAction(MediaPlaybackService.ACTION_PRELOAD_NEXT);
            intent.putExtra("url", url != null ? url : "");
            intent.putExtra("title", title != null ? title : "");
            intent.putExtra("artist", artist != null ? artist : "");
            intent.putExtra("album", album != null ? album : "");
            intent.putExtra("imageUrl", imageUrl != null ? imageUrl : "");
            mActivity.startService(intent);
        } catch (Exception ignored) {}
    }

    @JavascriptInterface
    public void toggleNativePlayPause() {
        try {
            Intent intent = new Intent(mActivity, MediaPlaybackService.class);
            intent.setAction(MediaPlaybackService.ACTION_TOGGLE_NATIVE);
            mActivity.startService(intent);
        } catch (Exception ignored) {}
    }

    @JavascriptInterface
    public void seekNativeAudio(long posMs) {
        try {
            Intent intent = new Intent(mActivity, MediaPlaybackService.class);
            intent.setAction(MediaPlaybackService.ACTION_SEEK_NATIVE);
            intent.putExtra("positionMs", posMs);
            mActivity.startService(intent);
        } catch (Exception ignored) {}
    }

    @JavascriptInterface
    public void stopNativeAudio() {
        try {
            Intent intent = new Intent(mActivity, MediaPlaybackService.class);
            intent.setAction(MediaPlaybackService.ACTION_STOP_NATIVE);
            mActivity.startService(intent);
        } catch (Exception ignored) {}
    }

    @JavascriptInterface
    public void updateMediaNotification(String title, String artist, String album, String imageUrl, boolean isPlaying, long durationMs, long positionMs) {
        if (!MainActivity.isBackgroundPlayAllowed(mActivity)) {
            return;
        }
        try {
            Intent intent = new Intent(mActivity, MediaPlaybackService.class);
            intent.setAction(MediaPlaybackService.ACTION_UPDATE);
            intent.putExtra("title", title != null ? title : "VibeTunes");
            intent.putExtra("artist", artist != null ? artist : "Artist");
            intent.putExtra("album", album != null ? album : "");
            intent.putExtra("imageUrl", imageUrl != null ? imageUrl : "");
            intent.putExtra("isPlaying", isPlaying);
            intent.putExtra("durationMs", durationMs);
            intent.putExtra("positionMs", positionMs);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                mActivity.startForegroundService(intent);
            } else {
                mActivity.startService(intent);
            }
        } catch (Exception ignored) {}
    }

    private volatile boolean mUpdateDownloadCancelled = false;

    @JavascriptInterface
    public void savePersistentValue(String key, String val) {
        if (key == null || key.isEmpty()) return;
        try {
            mActivity.getSharedPreferences("vibetunes_prefs", Context.MODE_PRIVATE)
                    .edit()
                    .putString("persist_" + key, val != null ? val : "")
                    .apply();
        } catch (Exception ignored) {}
    }

    @JavascriptInterface
    public String getPersistentValue(String key) {
        if (key == null || key.isEmpty()) return "";
        try {
            return mActivity.getSharedPreferences("vibetunes_prefs", Context.MODE_PRIVATE)
                    .getString("persist_" + key, "");
        } catch (Exception e) {
            return "";
        }
    }

    @JavascriptInterface
    public void cancelApkUpdateDownload() {
        mUpdateDownloadCancelled = true;
    }

    @JavascriptInterface
    public void downloadAndInstallApk(final String apkUrl) {
        if (apkUrl == null || apkUrl.isEmpty()) return;
        mUpdateDownloadCancelled = false;
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !mActivity.getPackageManager().canRequestPackageInstalls()) {
            mHandler.post(() -> {
                Toast.makeText(mActivity, "Allow 'Install unknown apps' for VibeTunes, then tap Update Now", Toast.LENGTH_LONG).show();
                try {
                    Intent permIntent = new Intent(android.provider.Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:" + mActivity.getPackageName()));
                    mActivity.startActivity(permIntent);
                } catch (Exception ignored) {}
            });
            MainActivity.dispatchUpdateProgress(0, "permission");
            return;
        }
        new Thread(() -> {
            java.net.HttpURLConnection conn = null;
            try {
                MainActivity.dispatchUpdateProgress(1, "downloading");
                java.io.File dir = new java.io.File(mActivity.getCacheDir(), "updates");
                if (!dir.exists()) dir.mkdirs();
                java.io.File outFile = new java.io.File(dir, "vibetunes-update.apk");
                if (outFile.exists()) outFile.delete();

                String target = apkUrl;
                for (int hop = 0; hop < 6; hop++) {
                    java.net.URL u = new java.net.URL(target);
                    conn = (java.net.HttpURLConnection) u.openConnection();
                    conn.setInstanceFollowRedirects(true);
                    conn.setConnectTimeout(10000);
                    conn.setReadTimeout(20000);
                    conn.setRequestProperty("User-Agent", "VibeTunes-Updater");
                    conn.connect();
                    int code = conn.getResponseCode();
                    if (code >= 300 && code < 400) {
                        String loc = conn.getHeaderField("Location");
                        conn.disconnect();
                        if (loc == null || loc.isEmpty()) break;
                        target = new java.net.URL(u, loc).toString();
                        continue;
                    }
                    break;
                }
                if (conn == null || conn.getResponseCode() >= 400) {
                    MainActivity.dispatchUpdateProgress(0, "error");
                    return;
                }
                long total = conn.getContentLengthLong();
                long downloaded = 0;
                int lastPct = 0;
                try (java.io.InputStream in = conn.getInputStream();
                     java.io.FileOutputStream out = new java.io.FileOutputStream(outFile)) {
                    byte[] buf = new byte[16384];
                    int n;
                    while ((n = in.read(buf)) != -1) {
                        if (mUpdateDownloadCancelled) {
                            MainActivity.dispatchUpdateProgress(0, "cancelled");
                            return;
                        }
                        out.write(buf, 0, n);
                        downloaded += n;
                        if (total > 0) {
                            int pct = (int) Math.min(99, (downloaded * 100L) / total);
                            if (pct > lastPct) {
                                lastPct = pct;
                                MainActivity.dispatchUpdateProgress(pct, "downloading");
                            }
                        }
                    }
                    out.flush();
                }
                MainActivity.dispatchUpdateProgress(100, "installing");
                mHandler.post(() -> {
                    try {
                        Uri uri = ApkFileProvider.getApkUri(outFile);
                        Intent install = new Intent(Intent.ACTION_VIEW);
                        install.setDataAndType(uri, "application/vnd.android.package-archive");
                        install.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
                        mActivity.startActivity(install);
                    } catch (Exception e) {
                        Toast.makeText(mActivity, "Install failed: " + e.getMessage(), Toast.LENGTH_LONG).show();
                        MainActivity.dispatchUpdateProgress(0, "error");
                    }
                });
            } catch (Exception e) {
                MainActivity.dispatchUpdateProgress(0, "error");
            } finally {
                if (conn != null) {
                    try { conn.disconnect(); } catch (Exception ignored) {}
                }
            }
        }).start();
    }

    public void cleanup() {
        if (mWakeLock != null && mWakeLock.isHeld()) {
            try {
                mWakeLock.release();
            } catch (Exception ignored) {}
        }
    }
}

class ToastTask implements Runnable {
    private Activity activity;
    private String msg;
    public ToastTask(Activity a, String m) {
        this.activity = a;
        this.msg = m;
    }
    @Override
    public void run() {
        Toast.makeText(activity, msg, Toast.LENGTH_SHORT).show();
    }
}

class ScreenTask implements Runnable {
    private Activity activity;
    private boolean keep;
    public ScreenTask(Activity a, boolean k) {
        this.activity = a;
        this.keep = k;
    }
    @Override
    public void run() {
        if (keep) {
            activity.getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        } else {
            activity.getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        }
    }
}
