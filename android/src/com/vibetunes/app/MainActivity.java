package com.vibetunes.app;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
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

    private WebView mWebView;
    private AndroidBridge mBridge;
    private long mLastBackPressTime = 0;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        requestWindowFeature(Window.FEATURE_NO_TITLE);
        Window window = getWindow();
        window.clearFlags(WindowManager.LayoutParams.FLAG_TRANSLUCENT_STATUS);
        window.addFlags(WindowManager.LayoutParams.FLAG_DRAWS_SYSTEM_BAR_BACKGROUNDS);
        window.setStatusBarColor(Color.parseColor("#090A0D"));
        window.setNavigationBarColor(Color.parseColor("#090A0D"));

        FrameLayout rootLayout = new FrameLayout(this);
        rootLayout.setBackgroundColor(Color.parseColor("#090A0D"));

        mWebView = new WebView(this);
        mWebView.setBackgroundColor(Color.parseColor("#090A0D"));
        mWebView.setOverScrollMode(View.OVER_SCROLL_NEVER);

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
        mWebView.setWebChromeClient(new MainWebChromeClient());
        mWebView.addJavascriptInterface(mBridge, "AndroidBridge");

        rootLayout.addView(mWebView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT));

        setContentView(rootLayout);

        mWebView.loadUrl("file:///android_asset/www/index.html");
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
        super.onDestroy();
        if (mBridge != null) {
            mBridge.cleanup();
        }
        if (mWebView != null) {
            mWebView.destroy();
        }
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
    @Override
    public boolean onConsoleMessage(ConsoleMessage cm) {
        return true;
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
