package com.vibetunes.app;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.ConsoleMessage;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.Toast;

public class MainActivity extends Activity {

    private static final int REQ_POST_NOTIFICATIONS = 9001;
    private static final int REQ_FILE_CHOOSER = 9002;
    private static final String PREFS_NAME = "vibetunes_prefs";
    private static final String KEY_BG_ALLOWED = "bg_play_allowed";
    private static final String KEY_BG_PROMPTED = "bg_play_prompted_v2";

    private static MainActivity sInstance;

    private WebView mWebView;
    private AndroidBridge mBridge;
    private ValueCallback<Uri[]> mFilePathCallback;
    private long mLastBackPressTime = 0;
    private boolean mPromptedThisSession = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        sInstance = this;

        requestWindowFeature(Window.FEATURE_NO_TITLE);
        Window window = getWindow();
        window.clearFlags(WindowManager.LayoutParams.FLAG_TRANSLUCENT_STATUS);
        window.addFlags(WindowManager.LayoutParams.FLAG_DRAWS_SYSTEM_BAR_BACKGROUNDS);
        window.setStatusBarColor(Color.parseColor("#090A0D"));
        window.setNavigationBarColor(Color.parseColor("#090A0D"));
        window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_PAN);

        FrameLayout rootLayout = new FrameLayout(this);
        rootLayout.setBackgroundColor(Color.parseColor("#090A0D"));

        mWebView = new BackgroundWebView(this);
        mWebView.setBackgroundColor(Color.parseColor("#090A0D"));
        mWebView.setOverScrollMode(View.OVER_SCROLL_NEVER);
        mWebView.setLayerType(View.LAYER_TYPE_HARDWARE, null);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            mWebView.setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_IMPORTANT, false);
        }

        WebSettings settings = mWebView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setAllowFileAccess(true);
        settings.setAllowContentAccess(true);
        settings.setAllowFileAccessFromFileURLs(true);
        settings.setAllowUniversalAccessFromFileURLs(true);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setLoadWithOverviewMode(true);
        settings.setUseWideViewPort(true);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        settings.setTextZoom(100);
        settings.setUserAgentString(settings.getUserAgentString() + " VibeTunesAndroid/1.0");

        mBridge = new AndroidBridge(this);

        mWebView.setWebViewClient(new MainWebViewClient(this));
        mWebView.setWebChromeClient(new MainWebChromeClient(this));
        mWebView.addJavascriptInterface(mBridge, "AndroidBridge");

        rootLayout.addView(mWebView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT));

        setContentView(rootLayout);

        mWebView.loadUrl("file:///android_asset/www/index.html");

        promptBackgroundPlayPermission(false);
        handleDeepLinkIntent(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleDeepLinkIntent(intent);
    }

    private void handleDeepLinkIntent(Intent intent) {
        if (intent == null || intent.getData() == null) return;
        Uri data = intent.getData();
        if ("vibetunes".equals(data.getScheme()) && "auth".equals(data.getHost())) {
            String uid = data.getQueryParameter("uid");
            String name = data.getQueryParameter("name");
            String email = data.getQueryParameter("email");
            String photo = data.getQueryParameter("photo");
            if (uid != null && !uid.isEmpty() && mWebView != null) {
                final String js = String.format(
                        "if(window.__onGoogleAuthDeepLink) window.__onGoogleAuthDeepLink(%s,%s,%s,%s);",
                        org.json.JSONObject.quote(uid),
                        org.json.JSONObject.quote(name != null ? name : ""),
                        org.json.JSONObject.quote(email != null ? email : ""),
                        org.json.JSONObject.quote(photo != null ? photo : "")
                );
                mWebView.postDelayed(() -> mWebView.evaluateJavascript(js, null), 350);
            }
        }
    }

    public static boolean isBackgroundPlayAllowed(Context ctx) {
        SharedPreferences prefs = ctx.getSharedPreferences(PREFS_NAME, MODE_PRIVATE);
        boolean userAllowed = prefs.getBoolean(KEY_BG_ALLOWED, false);
        if (!userAllowed) return false;
        if (Build.VERSION.SDK_INT >= 33) {
            return ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED;
        }
        return true;
    }

    public void promptBackgroundPlayPermission(boolean force) {
        if (isBackgroundPlayAllowed(this)) {
            return;
        }
        if (mPromptedThisSession && !force) {
            return;
        }
        mPromptedThisSession = true;
        SharedPreferences prefs = getSharedPreferences(PREFS_NAME, MODE_PRIVATE);

        new AlertDialog.Builder(this)
                .setTitle("Allow Background Play & Controls?")
                .setMessage("Allow VibeTunes to play music in the background and show persistent media controls on your notification bar and lock screen. If denied, music will pause when you leave the app.")
                .setCancelable(false)
                .setPositiveButton("Allow", (dialog, which) -> {
                    prefs.edit()
                            .putBoolean(KEY_BG_PROMPTED, true)
                            .putBoolean(KEY_BG_ALLOWED, true)
                            .apply();
                    if (Build.VERSION.SDK_INT >= 33 &&
                            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
                        requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_POST_NOTIFICATIONS);
                    } else if (mWebView != null) {
                        mWebView.evaluateJavascript("if(typeof syncApkMediaNotification==='function') syncApkMediaNotification();", null);
                    }
                })
                .setNegativeButton("Deny", (dialog, which) -> {
                    prefs.edit()
                            .putBoolean(KEY_BG_PROMPTED, true)
                            .putBoolean(KEY_BG_ALLOWED, false)
                            .apply();
                    Toast.makeText(this, "Background playback disabled", Toast.LENGTH_SHORT).show();
                })
                .show();
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_POST_NOTIFICATIONS) {
            boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            getSharedPreferences(PREFS_NAME, MODE_PRIVATE)
                    .edit()
                    .putBoolean(KEY_BG_ALLOWED, granted)
                    .apply();
            if (granted && mWebView != null) {
                mWebView.evaluateJavascript("if(typeof syncApkMediaNotification==='function') syncApkMediaNotification();", null);
            } else if (!granted) {
                Toast.makeText(this, "Notification permission denied: background play disabled", Toast.LENGTH_SHORT).show();
            }
        }
    }

    public static void dispatchMediaAction(final String action) {
        final MainActivity act = sInstance;
        if (act == null || act.mWebView == null) return;
        act.runOnUiThread(() -> {
            if ("togglePlayPause".equals(action)) {
                act.mWebView.evaluateJavascript("if(typeof togglePlayPause==='function') togglePlayPause();", null);
            } else if ("next".equals(action)) {
                act.mWebView.evaluateJavascript("if(typeof playNextTrack==='function') playNextTrack();", null);
            } else if ("prev".equals(action)) {
                act.mWebView.evaluateJavascript("if(typeof playPrevTrack==='function') playPrevTrack();", null);
            }
        });
    }

    public static void dispatchMediaSeek(final long posMs) {
        final MainActivity act = sInstance;
        if (act == null || act.mWebView == null) return;
        final double sec = posMs / 1000.0;
        act.runOnUiThread(() -> {
            act.mWebView.evaluateJavascript("if(typeof seekToSeconds==='function') seekToSeconds(" + sec + ");", null);
        });
    }

    public static void dispatchNativePlaybackState(final boolean playing, final double posSec, final double durSec) {
        final MainActivity act = sInstance;
        if (act == null || act.mWebView == null) return;
        act.runOnUiThread(() -> {
            act.mWebView.evaluateJavascript("if(window.__onNativePlaybackState) window.__onNativePlaybackState(" + playing + "," + posSec + "," + durSec + ");", null);
        });
    }

    public static void dispatchNativeTimeUpdate(final double posSec, final double durSec) {
        final MainActivity act = sInstance;
        if (act == null || act.mWebView == null) return;
        act.runOnUiThread(() -> {
            act.mWebView.evaluateJavascript("if(window.__onNativeTimeUpdate) window.__onNativeTimeUpdate(" + posSec + "," + durSec + ");", null);
        });
    }

    public static void dispatchNativeTrackEnded() {
        final MainActivity act = sInstance;
        if (act == null || act.mWebView == null) return;
        act.runOnUiThread(() -> {
            act.mWebView.evaluateJavascript("if(window.__onNativeTrackEnded) window.__onNativeTrackEnded();", null);
        });
    }

    public static void dispatchNativeTrackAutoAdvanced() {
        final MainActivity act = sInstance;
        if (act == null || act.mWebView == null) return;
        act.runOnUiThread(() -> {
            act.mWebView.evaluateJavascript("if(window.__onNativeTrackAutoAdvanced) window.__onNativeTrackAutoAdvanced();", null);
        });
    }

    public static void dispatchUpdateProgress(final int pct, final String status) {
        final MainActivity act = sInstance;
        if (act == null || act.mWebView == null) return;
        act.runOnUiThread(() -> {
            act.mWebView.evaluateJavascript(
                    "if(window.__onApkUpdateProgress) window.__onApkUpdateProgress(" + pct + "," + org.json.JSONObject.quote(status) + ");",
                    null
            );
        });
    }

    public static void dispatchNativePlaybackError() {
        final MainActivity act = sInstance;
        if (act == null || act.mWebView == null) return;
        act.runOnUiThread(() -> {
            act.mWebView.evaluateJavascript("if(window.__onNativePlaybackError) window.__onNativePlaybackError();", null);
        });
    }

    @Override
    protected void onPause() {
        super.onPause();
        if (mWebView != null && isBackgroundPlayAllowed(this)) {
            mWebView.onResume();
            mWebView.resumeTimers();
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (mWebView != null) {
            mWebView.onResume();
            mWebView.resumeTimers();
        }
    }

    public void openFileChooserForWebView(ValueCallback<Uri[]> callback) {
        if (mFilePathCallback != null) {
            mFilePathCallback.onReceiveValue(null);
        }
        mFilePathCallback = callback;
        try {
            Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
            intent.addCategory(Intent.CATEGORY_OPENABLE);
            intent.setType("image/*");
            startActivityForResult(Intent.createChooser(intent, "Choose Cover Image"), REQ_FILE_CHOOSER);
        } catch (Exception e) {
            if (mFilePathCallback != null) {
                mFilePathCallback.onReceiveValue(null);
                mFilePathCallback = null;
            }
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_FILE_CHOOSER) {
            if (mFilePathCallback != null) {
                Uri[] results = null;
                if (resultCode == RESULT_OK && data != null && data.getData() != null) {
                    results = new Uri[]{data.getData()};
                }
                mFilePathCallback.onReceiveValue(results);
                mFilePathCallback = null;
            }
        }
    }

    @Override
    protected void onStop() {
        super.onStop();
        if (!isBackgroundPlayAllowed(this) && mWebView != null) {
            mWebView.evaluateJavascript("if(typeof window.__pauseForBackgroundRestriction==='function') window.__pauseForBackgroundRestriction();", null);
            try {
                Intent stopIntent = new Intent(this, MediaPlaybackService.class);
                stopIntent.setAction(MediaPlaybackService.ACTION_STOP);
                startService(stopIntent);
            } catch (Exception ignored) {}
        }
    }

    @Override
    public void onBackPressed() {
        if (mWebView != null) {
            mWebView.evaluateJavascript("window.__onAndroidBackPressed ? window.__onAndroidBackPressed() : false", new MainBackCallback(this, mWebView));
            return;
        }
        handleExitConfirmation();
    }

    public void handleExitConfirmation() {
        long now = System.currentTimeMillis();
        if (now - mLastBackPressTime < 2000) {
            finish();
        } else {
            mLastBackPressTime = now;
            Toast.makeText(this, "Press back again to exit VibeTunes", Toast.LENGTH_SHORT).show();
        }
    }

    @Override
    protected void onDestroy() {
        if (sInstance == this) {
            sInstance = null;
        }
        if (mBridge != null) {
            mBridge.cleanup();
        }
        if (mWebView != null) {
            mWebView.destroy();
        }
        super.onDestroy();
    }
}

class MainWebViewClient extends WebViewClient {
    private Activity activity;
    public MainWebViewClient(Activity a) { this.activity = a; }

    @Override
    public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
        String url = request.getUrl().toString();
        if (url.startsWith("http://") || url.startsWith("https://")) {
            if (url.contains("accounts.google.com") || url.contains("github.com")) {
                try {
                    Intent browserIntent = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
                    activity.startActivity(browserIntent);
                    return true;
                } catch (Exception e) {
                    return false;
                }
            }
        }
        return false;
    }
}

class MainWebChromeClient extends WebChromeClient {
    private final MainActivity activity;
    public MainWebChromeClient(MainActivity a) { this.activity = a; }

    @Override
    public boolean onConsoleMessage(ConsoleMessage cm) {
        return true;
    }

    @Override
    public boolean onShowFileChooser(WebView webView, ValueCallback<Uri[]> filePathCallback, FileChooserParams fileChooserParams) {
        if (activity != null) {
            activity.openFileChooserForWebView(filePathCallback);
            return true;
        }
        return false;
    }
}

class MainBackCallback implements ValueCallback<String> {
    private MainActivity activity;
    private WebView webView;
    public MainBackCallback(MainActivity a, WebView wv) {
        this.activity = a;
        this.webView = wv;
    }
    @Override
    public void onReceiveValue(String value) {
        if ("true".equals(value)) {
            return;
        }
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
        } else {
            activity.handleExitConfirmation();
        }
    }
}

class BackgroundWebView extends WebView {
    public BackgroundWebView(Context context) {
        super(context);
    }

    @Override
    public void dispatchWindowVisibilityChanged(int visibility) {
        if ((visibility == View.GONE || visibility == View.INVISIBLE) && MainActivity.isBackgroundPlayAllowed(getContext())) {
            super.dispatchWindowVisibilityChanged(View.VISIBLE);
        } else {
            super.dispatchWindowVisibilityChanged(visibility);
        }
    }

    @Override
    protected void onWindowVisibilityChanged(int visibility) {
        if (visibility != View.GONE && visibility != View.INVISIBLE) {
            super.onWindowVisibilityChanged(visibility);
        } else if (MainActivity.isBackgroundPlayAllowed(getContext())) {
            super.onWindowVisibilityChanged(View.VISIBLE);
        } else {
            super.onWindowVisibilityChanged(visibility);
        }
    }
}
