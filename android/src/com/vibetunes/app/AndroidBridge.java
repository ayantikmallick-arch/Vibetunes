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
    public void openExternalUrl(String url) {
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
