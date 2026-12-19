package com.piworkspaces.remote;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.app.KeyguardManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.DialogInterface;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.speech.RecognizerIntent;
import android.net.Uri;
import android.os.Build;
import android.graphics.Color;
import android.graphics.Insets;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;
import org.json.JSONObject;
import java.security.SecureRandom;
import java.util.ArrayList;

/** Thin WebView shell around the Pi Workspaces remote page. */
public class MainActivity extends Activity {
    private static final String PREFS = "remote";
    private static final int REQ_FILE = 1001;
    private static final int REQ_AUTH = 1002;
    private static final int REQ_VOICE = 1003;
    private volatile String pendingLive = null;
    private ValueCallback<Uri[]> fileCallback;
    private boolean authInFlight = false;
    private WebView web;
    private FrameLayout root;
    private SharedPreferences prefs;
    private volatile boolean resumed = false;

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
    }

    @Override
    protected void onPause() {
        resumed = false;
        super.onPause();
    }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#F6F1FB"));
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        web.setWebViewClient(new WebViewClient());
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                if (fileCallback != null) fileCallback.onReceiveValue(null);
                fileCallback = callback;
                try {
                    startActivityForResult(params.createIntent(), REQ_FILE);
                    return true;
                } catch (Exception exc) {
                    fileCallback = null;
                    return false;
                }
            }
        });
        web.addJavascriptInterface(new NotifyBridge(), "PiNotify");
        web.addJavascriptInterface(new AuthBridge(), "PiAuth");
        web.addJavascriptInterface(new VoiceBridge(), "PiVoice");
        pendingLive = getIntent() == null ? null : getIntent().getStringExtra("live");
        createNotificationChannel();
        requestNotifyPermission();
        root = new FrameLayout(this);
        root.setBackgroundColor(Color.parseColor("#F6F1FB"));
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);
        applySystemBars(false);

        // Android 15 draws edge-to-edge; pad the WebView by system bars and IME
        // so CSS pixels and touch coordinates stay aligned above the nav bar.
        if (Build.VERSION.SDK_INT >= 30) {
            getWindow().setDecorFitsSystemWindows(false);
            root.setOnApplyWindowInsetsListener((v, insets) -> {
                Insets bars = insets.getInsets(
                        WindowInsets.Type.systemBars() | WindowInsets.Type.ime());
                v.setPadding(0, bars.top, 0, bars.bottom);
                return WindowInsets.CONSUMED;
            });
        }

        String fromIntent = getIntent() == null ? null : getIntent().getStringExtra("url");
        if (fromIntent != null && !fromIntent.isEmpty()) {
            openUrl(fromIntent);
            return;
        }
        String saved = prefs.getString("url", "");
        if (saved.isEmpty()) {
            promptUrl();
        } else {
            web.loadUrl(saved);
        }
    }

    private void promptUrl() {
        EditText field = new EditText(this);
        field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        field.setHint("https://pi.example.com/?token=…");
        field.setText(prefs.getString("url", ""));
        AlertDialog.Builder builder = new AlertDialog.Builder(this)
                .setTitle("服务器地址")
                .setMessage("填写 Pi Workspaces 远控地址（可含 ?token=…）")
                .setView(field)
                .setPositiveButton("打开", new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        String url = field.getText().toString().trim();
                        if (url.isEmpty()) {
                            finish();
                            return;
                        }
                        if (!url.contains("://")) {
                            url = "http://" + url;
                        }
                        prefs.edit().putString("url", url).apply();
                        web.loadUrl(url);
                    }
                })
                .setNegativeButton("取消", new DialogInterface.OnClickListener() {
                    @Override
                    public void onClick(DialogInterface dialog, int which) {
                        finish();
                    }
                });
        builder.show();
    }

    private void openUrl(String url) {
        if (!url.contains("://")) {
            url = "http://" + url;
        }
        prefs.edit().putString("url", url).apply();
        web.loadUrl(url);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == REQ_FILE) {
            if (fileCallback != null) {
                Uri[] results = null;
                if (resultCode == RESULT_OK && data != null) {
                    if (data.getClipData() != null) {
                        int count = data.getClipData().getItemCount();
                        results = new Uri[count];
                        for (int i = 0; i < count; i++) {
                            results[i] = data.getClipData().getItemAt(i).getUri();
                        }
                    } else if (data.getData() != null) {
                        results = new Uri[]{data.getData()};
                    }
                }
                fileCallback.onReceiveValue(results);
                fileCallback = null;
            }
            return;
        }
        if (requestCode == REQ_AUTH) {
            resolveAuth(resultCode == RESULT_OK);
            return;
        }
        if (requestCode == REQ_VOICE) {
            String text = null;
            if (resultCode == RESULT_OK && data != null) {
                ArrayList<String> hits = data.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS);
                if (hits != null && !hits.isEmpty()) text = hits.get(0);
            }
            resolveVoice(text);
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    private void resolveVoice(String text) {
        String arg = text == null ? "null" : JSONObject.quote(text);
        web.evaluateJavascript(
                "window.__piVoiceResult && window.__piVoiceResult(" + arg + ")", null);
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        String live = intent == null ? null : intent.getStringExtra("live");
        if (live != null && !live.isEmpty()) {
            pendingLive = live;
            web.evaluateJavascript(
                    "window.__piOpenLive && window.__piOpenLive(" + JSONObject.quote(live) + ")", null);
        }
    }

    /** System speech recognizer (Google app handles the mic permission). */
    private class VoiceBridge {
        @JavascriptInterface
        public void start() {
            runOnUiThread(() -> {
                Intent intent = new Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH);
                intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM);
                intent.putExtra(RecognizerIntent.EXTRA_LANGUAGE, "zh-CN");
                intent.putExtra(RecognizerIntent.EXTRA_PROMPT, "说点什么…");
                try {
                    startActivityForResult(intent, REQ_VOICE);
                } catch (Exception exc) {
                    resolveVoice(null);
                }
            });
        }
    }

    private void resolveAuth(boolean ok) {
        if (!authInFlight) return;
        authInFlight = false;
        web.evaluateJavascript(
                "window.__piAuthResolve && window.__piAuthResolve(" + (ok ? "true" : "false") + ")", null);
    }

    /** Device credential (PIN/pattern/fingerprint) + per-install secret for PIN unlock. */
    private class AuthBridge {
        @JavascriptInterface
        public void authenticate() {
            runOnUiThread(() -> {
                KeyguardManager km = (KeyguardManager) getSystemService(Context.KEYGUARD_SERVICE);
                Intent intent = km == null ? null
                        : km.createConfirmDeviceCredentialIntent("解锁 Pi 远控", "验证设备密码或指纹");
                if (intent == null) {
                    resolveAuth(false);
                    return;
                }
                authInFlight = true;
                try {
                    startActivityForResult(intent, REQ_AUTH);
                } catch (Exception exc) {
                    authInFlight = false;
                    resolveAuth(false);
                }
            });
        }

        @JavascriptInterface
        public String deviceSecret() {
            String secret = prefs.getString("device_secret", "");
            if (secret.isEmpty()) {
                byte[] buf = new byte[24];
                new SecureRandom().nextBytes(buf);
                StringBuilder sb = new StringBuilder();
                for (byte b : buf) sb.append(String.format("%02x", b));
                secret = sb.toString();
                prefs.edit().putString("device_secret", secret).apply();
            }
            return secret;
        }
    }

    /** Match the system bar strip and icon tint with the page theme. */
    private void applySystemBars(boolean dark) {
        root.setBackgroundColor(Color.parseColor(dark ? "#1B1630" : "#F6F1FB"));
        web.setBackgroundColor(Color.parseColor(dark ? "#1B1630" : "#F6F1FB"));
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController c = getWindow().getInsetsController();
            if (c != null) {
                int mask = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                c.setSystemBarsAppearance(dark ? 0 : mask, mask);
            }
        }
    }

    private void createNotificationChannel() {
        if (Build.VERSION.SDK_INT < 26) return;
        NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        NotificationChannel channel = new NotificationChannel(
                "pi", "Pi 消息", NotificationManager.IMPORTANCE_HIGH);
        channel.setDescription("会话回复完成或需要确认时的通知");
        nm.createNotificationChannel(channel);
    }

    private void requestNotifyPermission() {
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
        }
    }

    /** JS bridge: window.PiNotify.notify(title, body) / isForeground(). */
    private class NotifyBridge {
        @JavascriptInterface
        public boolean isForeground() {
            return resumed;
        }

        @JavascriptInterface
        public void setTheme(final String theme) {
            runOnUiThread(() -> applySystemBars("dark".equals(theme)));
        }

        @JavascriptInterface
        public void setStreaming(final boolean active) {
            runOnUiThread(() -> {
                Intent svc = new Intent(MainActivity.this, KeepAliveService.class);
                try {
                    if (active) {
                        if (Build.VERSION.SDK_INT >= 26) startForegroundService(svc);
                        else startService(svc);
                    } else {
                        stopService(svc);
                    }
                } catch (Exception ignored) {
                    // Foreground-service restrictions: chat keeps running without keep-alive.
                }
            });
        }

        @JavascriptInterface
        public String consumeOpenLive() {
            String live = pendingLive;
            pendingLive = null;
            return live == null ? "" : live;
        }

        @JavascriptInterface
        public void notify(String title, String body, String liveId) {
            Intent open = new Intent(MainActivity.this, MainActivity.class);
            open.setFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            if (liveId != null && !liveId.isEmpty() && !"undefined".equals(liveId) && !"null".equals(liveId)) {
                open.putExtra("live", liveId);
            }
            int flags = PendingIntent.FLAG_UPDATE_CURRENT;
            if (Build.VERSION.SDK_INT >= 23) flags |= PendingIntent.FLAG_IMMUTABLE;
            PendingIntent pending = PendingIntent.getActivity(MainActivity.this, 0, open, flags);
            Notification.Builder builder = Build.VERSION.SDK_INT >= 26
                    ? new Notification.Builder(MainActivity.this, "pi")
                    : new Notification.Builder(MainActivity.this);
            builder.setSmallIcon(android.R.drawable.stat_notify_chat)
                    .setContentTitle(title == null ? "Pi" : title)
                    .setContentText(body == null ? "" : body)
                    .setStyle(new Notification.BigTextStyle().bigText(body == null ? "" : body))
                    .setAutoCancel(true)
                    .setContentIntent(pending);
            if (Build.VERSION.SDK_INT < 26) builder.setPriority(Notification.PRIORITY_HIGH);
            NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
            try {
                nm.notify((int) (System.currentTimeMillis() % 100000), builder.build());
            } catch (SecurityException ignored) {
                // Notification permission was denied; the page still shows its own toast.
            }
        }
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }
}
