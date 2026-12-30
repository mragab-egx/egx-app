package com.alfachart.egx;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.content.pm.PackageManager;
import android.content.res.AssetManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.speech.RecognizerIntent;
import android.util.Base64;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.ConsoleMessage;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;

public class MainActivity extends Activity {
    /* the site is the app: a fix reaches the phone without a new install, and the data is
       always the newest refresh. The bundled copy under assets/ is only the offline fallback. */
    private static final String LIVE_HOST = "mragab-egx.github.io";
    private static final String LIVE_URL = "https://" + LIVE_HOST + "/egx-app/preview/index.html";
    private static final String VIRTUAL_HOST = "app.alfachart.local";
    private static final String OFFLINE_URL = "https://" + VIRTUAL_HOST + "/preview/index.html";
    private static final String START_URL = LIVE_URL;
    private static final int REQ_VOICE = 1001;
    private static final int REQ_MIC_PERM = 1002;

    private WebView webView;
    private PermissionRequest pendingWebPerm;

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        Window win = getWindow();
        win.addFlags(WindowManager.LayoutParams.FLAG_DRAWS_SYSTEM_BAR_BACKGROUNDS);
        win.setStatusBarColor(Color.parseColor("#07080B"));
        win.setNavigationBarColor(Color.parseColor("#07080B"));

        webView = new WebView(this);
        webView.setBackgroundColor(Color.parseColor("#07080B"));
        webView.setOverScrollMode(View.OVER_SCROLL_NEVER);
        setContentView(webView);

        WebSettings s = webView.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setBuiltInZoomControls(false);
        s.setDisplayZoomControls(false);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(true);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);

        webView.addJavascriptInterface(new AlfaBridge(), "AlfaAndroid");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (uri != null && VIRTUAL_HOST.equalsIgnoreCase(uri.getHost())) {
                    return serveAsset(uri.getPath());
                }
                return super.shouldInterceptRequest(view, request);
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (uri == null) return false;
                String scheme = uri.getScheme();
                if ("https".equalsIgnoreCase(scheme) || "http".equalsIgnoreCase(scheme)) {
                    if (VIRTUAL_HOST.equalsIgnoreCase(uri.getHost()) || LIVE_HOST.equalsIgnoreCase(uri.getHost())) {
                        return false;   /* the app's own pages stay inside the app */
                    }
                    try {
                        Intent intent = new Intent(Intent.ACTION_VIEW, uri);
                        startActivity(intent);
                        return true;
                    } catch (Exception ignored) {
                        return false;
                    }
                }
                return false;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, android.webkit.WebResourceError error) {
                /* only the page itself: a missing logo is not a reason to swap to the offline copy */
                if (request == null || !request.isForMainFrame()) return;
                String now = view.getUrl();
                if (now != null && now.startsWith("https://" + VIRTUAL_HOST)) return;   /* already offline */
                view.loadUrl(OFFLINE_URL);
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(final PermissionRequest request) {
                runOnUiThread(() -> {
                    String[] res = request.getResources();
                    boolean needsAudio = false;
                    for (String r : res) {
                        if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(r)) {
                            needsAudio = true;
                            break;
                        }
                    }
                    if (needsAudio && checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
                        pendingWebPerm = request;
                        requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_MIC_PERM);
                    } else {
                        request.grant(res);
                    }
                });
            }

            @Override
            public boolean onConsoleMessage(ConsoleMessage consoleMessage) {
                return true;
            }
        });

        webView.loadUrl(START_URL);
    }

    private WebResourceResponse serveAsset(String rawPath) {
        try {
            String path = rawPath == null ? "" : rawPath;
            while (path.startsWith("/")) path = path.substring(1);
            if (path.isEmpty()) path = "preview/index.html";
            if (path.contains("..")) return notFound();

            AssetManager am = getAssets();
            InputStream is = am.open(path);
            String mime = guessMime(path);
            String encoding = (mime.startsWith("text/") || mime.contains("json") || mime.contains("javascript") || mime.contains("svg")) ? "UTF-8" : null;
            Map<String, String> headers = new HashMap<>();
            headers.put("Access-Control-Allow-Origin", "*");
            headers.put("Cache-Control", "no-store");
            return new WebResourceResponse(mime, encoding, 200, "OK", headers, is);
        } catch (Exception e) {
            return notFound();
        }
    }

    private WebResourceResponse notFound() {
        Map<String, String> headers = new HashMap<>();
        headers.put("Access-Control-Allow-Origin", "*");
        return new WebResourceResponse(
                "text/plain",
                "UTF-8",
                404,
                "Not Found",
                headers,
                new ByteArrayInputStream("Not Found".getBytes())
        );
    }

    private String guessMime(String path) {
        String p = path.toLowerCase(Locale.US);
        if (p.endsWith(".html") || p.endsWith(".htm")) return "text/html";
        if (p.endsWith(".js") || p.endsWith(".mjs")) return "application/javascript";
        if (p.endsWith(".json")) return "application/json";
        if (p.endsWith(".css")) return "text/css";
        if (p.endsWith(".png")) return "image/png";
        if (p.endsWith(".jpg") || p.endsWith(".jpeg")) return "image/jpeg";
        if (p.endsWith(".webp")) return "image/webp";
        if (p.endsWith(".svg")) return "image/svg+xml";
        if (p.endsWith(".ico")) return "image/x-icon";
        if (p.endsWith(".woff2")) return "font/woff2";
        return "application/octet-stream";
    }

    @Override
    public void onBackPressed() {
        if (webView != null) {
            webView.evaluateJavascript(
                    "(function(){try{return window.__onAndroidBack?window.__onAndroidBack():'exit';}catch(e){return 'exit';}})()",
                    value -> {
                        if (value == null || value.contains("exit")) {
                            finish();
                        }
                    }
            );
        } else {
            super.onBackPressed();
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_MIC_PERM && pendingWebPerm != null) {
            if (grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
                pendingWebPerm.grant(pendingWebPerm.getResources());
            } else {
                pendingWebPerm.deny();
            }
            pendingWebPerm = null;
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_VOICE) {
            if (resultCode == RESULT_OK && data != null) {
                ArrayList<String> matches = data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
                if (matches != null && !matches.isEmpty()) {
                    final String text = matches.get(0);
                    final String escaped = text
                            .replace("\\", "\\\\")
                            .replace("'", "\\'")
                            .replace("\n", " ")
                            .replace("\r", " ");
                    runOnUiThread(() -> webView.evaluateJavascript(
                            "window.__onAndroidVoiceResult && window.__onAndroidVoiceResult('" + escaped + "')",
                            null
                    ));
                    return;
                }
            }
            runOnUiThread(() -> webView.evaluateJavascript(
                    "window.__onAndroidVoiceError && window.__onAndroidVoiceError('cancelled')",
                    null
            ));
        }
    }

    private class AlfaBridge {
        @JavascriptInterface
        public boolean isAndroid() {
            return true;
        }

        @JavascriptInterface
        public void setLandscape(final boolean landscape) {
            runOnUiThread(() -> setRequestedOrientation(
                    landscape
                            ? ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
                            : ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
            ));
        }

        @JavascriptInterface
        public void startVoice(final String lang) {
            runOnUiThread(() -> {
                try {
                    Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
                    intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
                    String l = (lang != null && !lang.isEmpty()) ? lang : "ar-EG";
                    intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, l);
                    intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_PREFERENCE, l);
                    intent.putExtra(RecognizerIntent.EXTRA_PROMPT, l.startsWith("ar") ? "تحدث الآن — AlfaChart" : "Speak now — AlfaChart");
                    startActivityForResult(intent, REQ_VOICE);
                } catch (Exception e) {
                    webView.evaluateJavascript(
                            "window.__onAndroidVoiceError && window.__onAndroidVoiceError('unavailable')",
                            null
                    );
                }
            });
        }

        @JavascriptInterface
        public void savePng(final String dataUrl, final String filename) {
            new Thread(() -> {
                try {
                    String b64 = dataUrl;
                    int comma = b64.indexOf(',');
                    if (comma >= 0) b64 = b64.substring(comma + 1);
                    byte[] bytes = Base64.decode(b64, Base64.DEFAULT);
                    String safeName = (filename != null && !filename.isEmpty()) ? filename.replaceAll("[^A-Za-z0-9._-]", "_") : "AlfaChart.png";

                    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                        ContentValues cv = new ContentValues();
                        cv.put(MediaStore.Images.Media.DISPLAY_NAME, safeName);
                        cv.put(MediaStore.Images.Media.MIME_TYPE, "image/png");
                        cv.put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/AlfaChart");
                        ContentResolver cr = getContentResolver();
                        Uri uri = cr.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, cv);
                        if (uri != null) {
                            try (OutputStream os = cr.openOutputStream(uri)) {
                                if (os != null) os.write(bytes);
                            }
                        }
                    } else {
                        File dir = new File(Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_PICTURES), "AlfaChart");
                        if (!dir.exists()) dir.mkdirs();
                        File f = new File(dir, safeName);
                        try (FileOutputStream fos = new FileOutputStream(f)) {
                            fos.write(bytes);
                        }
                    }
                    runOnUiThread(() -> Toast.makeText(MainActivity.this, "تم حفظ صورة الشارت في المعرض", Toast.LENGTH_SHORT).show());
                } catch (Exception e) {
                    runOnUiThread(() -> Toast.makeText(MainActivity.this, "تعذر حفظ الصورة", Toast.LENGTH_SHORT).show());
                }
            }).start();
        }
    }
}
