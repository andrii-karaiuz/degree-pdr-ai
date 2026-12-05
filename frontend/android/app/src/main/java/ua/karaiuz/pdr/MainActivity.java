package ua.karaiuz.pdr;

import android.content.Intent;
import android.content.res.Configuration;
import android.net.Uri;
import android.net.ConnectivityManager;
import android.net.NetworkCapabilities;
import android.net.http.SslError;
import android.os.Build;
import android.os.StatFs;
import android.os.SystemClock;
import android.provider.Settings;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import android.view.Gravity;
import android.view.View;
import android.webkit.SslErrorHandler;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebSettings;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.io.IOException;
import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.Collections;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import javax.crypto.KeyGenerator;
import javax.crypto.Mac;
import javax.crypto.SecretKey;
import androidx.activity.OnBackPressedCallback;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsCompat;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;
import com.getcapacitor.BridgeActivity;
import com.getcapacitor.BridgeWebViewClient;
import com.getcapacitor.CapConfig;

public class MainActivity extends BridgeActivity {
    private final Uri origin = Uri.parse(BuildConfig.PDR_SERVER_ORIGIN);
    private final ExecutorService offlineIo = Executors.newSingleThreadExecutor();
    private View offline;

    @Override
    protected void load() {
        config = new CapConfig.Builder(this)
            .setServerUrl(origin.toString())
            .setAppendedUserAgentString(" PDRAndroid/" + BuildConfig.VERSION_NAME
                + (BuildConfig.PDR_LOCAL_RESEARCH ? "" : " PDRStudyWebOnly"))
            .setWebContentsDebuggingEnabled(false)
            .setResolveServiceWorkerRequests(false)
            .create();
        super.load();
        WebView web = bridge.getWebView();
        installOfflineBridge(web);
        android.webkit.CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        web.getSettings().setSaveFormData(false);
        web.getSettings().setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        web.getSettings().setJavaScriptCanOpenWindowsAutomatically(false);
        web.getSettings().setSupportMultipleWindows(false);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            web.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        }
        FrameLayout container = findViewById(android.R.id.content);
        installOfflinePanel(container, web);
        WindowCompat.setDecorFitsSystemWindows(getWindow(), false);
        ViewCompat.setOnApplyWindowInsetsListener(container, (view, windowInsets) -> {
            int safeArea = WindowInsetsCompat.Type.systemBars() | WindowInsetsCompat.Type.displayCutout();
            Insets bars = windowInsets.getInsets(safeArea);
            int ime = windowInsets.getInsets(WindowInsetsCompat.Type.ime()).bottom;
            view.setPadding(bars.left, bars.top, bars.right, Math.max(bars.bottom, ime));
            return new WindowInsetsCompat.Builder(windowInsets)
                .setInsets(safeArea | WindowInsetsCompat.Type.ime(), Insets.NONE).build();
        });
        updateSystemBars();
        bridge.setWebViewClient(new BridgeWebViewClient(bridge) {
            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                // Keep the packaged renderer and the live API on the same HTTPS origin.
                // API requests and cookies go through WebView's normal TLS stack.
                Uri url = request.getUrl();
                if (request.isForMainFrame() && (!sameOrigin(url) || !"/".equals(url.getEncodedPath()))) {
                    return denied(false);
                }
                if (!sameOrigin(url)) return null;
                String path = url.getPath();
                if (!BuildConfig.PDR_LOCAL_RESEARCH && path != null && (path.equals("/api/account/pilot")
                    || path.startsWith("/api/account/pilot/") || path.startsWith("/api/account/offline/organizer/")
                    || path.equals("/api/account/offline/sync/research"))) return denied(true);
                if (!"GET".equals(request.getMethod())) return null;
                if ("/".equals(path)) return packagedAsset("index.html", "text/html");
                if ("/favicon.svg".equals(path)) return packagedAsset("favicon.svg", "image/svg+xml");
                if (path != null && path.startsWith("/offline-local/")) {
                    return new OfflineFiles(getFilesDir(), origin.toString()).contentResponse(path);
                }
                if (path == null || !path.matches("/(assets|brand)/[A-Za-z0-9._-]+")) return null;
                String mime = path.endsWith(".js") ? "text/javascript" : path.endsWith(".css") ? "text/css"
                    : path.endsWith(".png") ? "image/png" : path.endsWith(".webp") ? "image/webp"
                    : path.endsWith(".svg") ? "image/svg+xml" : path.endsWith(".woff2") ? "font/woff2" : null;
                return mime == null ? null : packagedAsset(path.substring(1), mime);
            }

            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri url = request.getUrl();
                if (!request.isForMainFrame() || sameOrigin(url) && "/".equals(url.getEncodedPath())) return false;
                if (request.hasGesture() && "https".equals(url.getScheme()) && url.getHost() != null && url.getUserInfo() == null) {
                    Intent browser = new Intent(Intent.ACTION_VIEW, url);
                    try { startActivity(browser); } catch (android.content.ActivityNotFoundException ignored) { }
                }
                return true;
            }

            @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) updateOfflinePanel(view, true);
            }

            @Override public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse response) {
                if (request.isForMainFrame() && response.getStatusCode() >= 500) updateOfflinePanel(view, true);
            }

            @Override public void onPageFinished(WebView view, String url) {
                super.onPageFinished(view, url);
                updateOfflinePanel(view, false);
            }

            @Override public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
                handler.cancel();
                Uri url = Uri.parse(error.getUrl());
                if (sameOrigin(url) && "/".equals(url.getPath())) updateOfflinePanel(view, true);
            }
        });
        web.stopLoading();
        String emailLink = takeEmailLink(getIntent());
        web.loadUrl(emailLink == null ? origin.toString() : emailLink);
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override public void handleOnBackPressed() {
                if (offline.getVisibility() != View.VISIBLE && web.canGoBack()) web.goBack();
                else moveTaskToBack(true);
            }
        });
    }

    @Override
    protected void onNewIntent(Intent intent) {
        String emailLink = takeEmailLink(intent);
        super.onNewIntent(intent);
        if (emailLink != null && bridge != null) bridge.getWebView().loadUrl(emailLink);
    }

    private String takeEmailLink(Intent intent) {
        if (intent == null || !Intent.ACTION_VIEW.equals(intent.getAction())) return null;
        Uri link = intent.getData();
        if (link == null || !"https://pdr.karaiuz.app".equals(origin.toString()) || !sameOrigin(link)
                || link.getEncodedUserInfo() != null || !"/email/link".equals(link.getEncodedPath())
                || !"email-link=1".equals(link.getEncodedQuery())) return null;
        String fragment = link.getEncodedFragment();
        if (fragment == null || !fragment.matches("email-(confirm|reset)/[A-Za-z0-9_-]{43}")) return null;
        intent.setData(null);
        return origin + "/?email-link=1#" + fragment;
    }

    private void installOfflineBridge(WebView web) {
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) return;
        WebViewCompat.addWebMessageListener(web, "PdrOfflineNative", Collections.singleton(origin.toString()),
            (view, message, source, mainFrame, reply) -> {
                Uri document = view.getUrl() == null ? Uri.EMPTY : Uri.parse(view.getUrl());
                if (!mainFrame || !sameOrigin(source) || !sameOrigin(document) || !"/".equals(document.getEncodedPath())) return;
                String action = message.getData();
                if ("clock".equals(action)) {
                    int boot = Settings.Global.getInt(getContentResolver(), Settings.Global.BOOT_COUNT, -1);
                    reply.postMessage(boot + ":" + SystemClock.elapsedRealtime() + ":" + new StatFs(getFilesDir().getPath()).getAvailableBytes() + ":1");
                } else if ("wifi".equals(action)) {
                    ConnectivityManager manager = getSystemService(ConnectivityManager.class);
                    var network = manager == null ? null : manager.getActiveNetwork();
                    var capabilities = network == null ? null : manager.getNetworkCapabilities(network);
                    reply.postMessage(capabilities != null && capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) ? "yes" : "no");
                } else if ("open-study-web".equals(action) && !BuildConfig.PDR_LOCAL_RESEARCH) {
                    Intent browser = new Intent(Intent.ACTION_VIEW, Uri.parse(origin + "/#pilot"));
                    browser.addCategory(Intent.CATEGORY_BROWSABLE);
                    try { startActivity(browser); reply.postMessage("ok"); }
                    catch (android.content.ActivityNotFoundException unavailable) { reply.postMessage("error"); }
                } else if ("persist-session".equals(action)) {
                    offlineIo.execute(() -> {
                        try {
                            android.webkit.CookieManager.getInstance().flush();
                            web.post(() -> reply.postMessage("ok"));
                        } catch (RuntimeException unavailable) {
                            web.post(() -> reply.postMessage("error"));
                        }
                    });
                } else if ("forget-session".equals(action)) {
                    var cookies = android.webkit.CookieManager.getInstance();
                    cookies.setCookie(origin.toString(), "pdr_account=; Path=/api; Max-Age=0; Secure; HttpOnly; SameSite=Strict",
                        success -> {
                            cookies.flush();
                            reply.postMessage(success ? "ok" : "error");
                        });
                } else if (action != null && action.startsWith("storage:")) {
                    offlineIo.execute(() -> {
                        String result;
                        try { result = new OfflineFiles(getFilesDir(), origin.toString()).execute(action.substring(8)); }
                        catch (Exception unavailable) { result = "error"; }
                        final String messageResult = result;
                        web.post(() -> reply.postMessage(messageResult));
                    });
                } else if (action != null && action.matches("key:[a-f0-9]{64}")) {
                    try {
                        reply.postMessage(offlineKey(action.substring(4)));
                    } catch (Exception unavailable) {
                        reply.postMessage("error");
                    }
                } else reply.postMessage("error");
            });
    }

    @Override
    public void onDestroy() {
        offlineIo.shutdown();
        super.onDestroy();
    }

    private String offlineKey(String challenge) throws Exception {
        final String alias = "pdr-offline-v1";
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        SecretKey key = (SecretKey) store.getKey(alias, null);
        if (key == null) {
            KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_HMAC_SHA256, "AndroidKeyStore");
            generator.init(new KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_SIGN).setKeySize(256).build());
            key = generator.generateKey();
        }
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(key);
        return Base64.encodeToString(mac.doFinal(challenge.getBytes(StandardCharsets.US_ASCII)), Base64.NO_WRAP);
    }

    private WebResourceResponse packagedAsset(String path, String mime) {
        try {
            Map<String, String> headers = new HashMap<>();
            headers.put("Cache-Control", "no-store");
            headers.put("X-Content-Type-Options", "nosniff");
            headers.put("Content-Security-Policy", "frame-ancestors 'none'");
            return new WebResourceResponse(mime, mime.startsWith("image/") ? null : "UTF-8", 200, "OK",
                headers, getAssets().open("public/" + path));
        } catch (IOException missing) {
            return new WebResourceResponse("text/plain", "UTF-8", 404, "Not Found", Collections.emptyMap(), null);
        }
    }

    private WebResourceResponse denied(boolean api) {
        byte[] body = (api ? "{\"detail\":\"Дослідження доступне у вебверсії\"}" : "")
            .getBytes(StandardCharsets.UTF_8);
        return new WebResourceResponse(api ? "application/json" : "text/plain", "UTF-8", 403, "Forbidden",
            Collections.singletonMap("Cache-Control", "no-store"), new ByteArrayInputStream(body));
    }

    private boolean sameOrigin(Uri url) {
        int expectedPort = origin.getPort() == -1 ? 443 : origin.getPort();
        int actualPort = url.getPort() == -1 ? 443 : url.getPort();
        return "https".equals(url.getScheme()) && origin.getHost().equalsIgnoreCase(url.getHost())
            && expectedPort == actualPort && url.getUserInfo() == null;
    }

    private void updateOfflinePanel(WebView web, boolean showIfShellMissing) {
        web.post(() -> web.evaluateJavascript("!!document.getElementById('root')", result -> {
            if ("true".equals(result)) offline.setVisibility(View.GONE);
            else if (showIfShellMissing) offline.setVisibility(View.VISIBLE);
        }));
    }

    private void installOfflinePanel(FrameLayout container, WebView web) {
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setGravity(Gravity.CENTER);
        int padding = (int)(24 * getResources().getDisplayMetrics().density);
        panel.setPadding(padding,padding,padding,padding);
        android.util.TypedValue color = new android.util.TypedValue();
        getTheme().resolveAttribute(android.R.attr.colorBackground, color, true);
        panel.setBackgroundColor(color.data);
        panel.setClickable(true);
        TextView message = new TextView(this);
        message.setText(R.string.server_unavailable);
        message.setTextSize(17);
        message.setGravity(Gravity.CENTER);
        message.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        panel.addView(message);
        Button retry = new Button(this);
        retry.setText(R.string.retry_connection);
        retry.setOnClickListener(v -> {
            panel.setVisibility(View.GONE);
            if (web.getUrl() != null && sameOrigin(Uri.parse(web.getUrl()))) web.reload();
            else web.loadUrl(origin.toString());
        });
        panel.addView(retry);
        Button local = new Button(this);
        local.setText(R.string.offline_profile);
        local.setOnClickListener(v -> {
            panel.setVisibility(View.GONE);
            web.loadUrl(origin.toString() + "/#offline");
        });
        panel.addView(local);
        container.addView(panel,new FrameLayout.LayoutParams(-1,-1));
        panel.setVisibility(View.GONE);
        offline=panel;
    }

    @Override public void onConfigurationChanged(Configuration configuration) {
        super.onConfigurationChanged(configuration);
        updateSystemBars();
    }

    private void updateSystemBars() {
        boolean dark = (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
        View content = findViewById(android.R.id.content);
        content.setBackgroundColor(dark ? 0xff14151a : 0xfff5f5f7);
        var bars = WindowCompat.getInsetsController(getWindow(), content);
        bars.setAppearanceLightStatusBars(!dark);
        bars.setAppearanceLightNavigationBars(!dark);
    }
}
