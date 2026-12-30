package com.zhiye.app;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.provider.Settings;
import android.os.Build;
import android.os.Bundle;
import android.os.SystemClock;
import android.util.Log;
import android.view.KeyEvent;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.TextView;
import android.widget.Toast;

import com.chaquo.python.Python;

import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.ArrayList;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {

    private static final String TAG = "Zhiye";
    private static final String LOCAL_HOST = "127.0.0.1";
    private static final String TOKEN_COOKIE = "zhiye_token";
    private static final int REQUEST_FILE = 1001;
    private static final int REQUEST_SAVE = 1002;
    private static final int REQUEST_INSTALL_PERMISSION = 1003;
    private static final long HEALTH_TIMEOUT_MS = 15000L;
    private static final int MAX_FILE_NAME_LENGTH = 120;
    private static final String EXPORT_DEFAULT_NAME = "知页-批注.md";
    private static final String NOTES_ZIP_NAME = "知页-记事本.zip";
    private static final String MINDMAP_ZIP_NAME = "知页-知识导图.zip";
    private static final String BATCH_ZIP_NAME = "知页-批量导出.zip";
    private static final long DOUBLE_BACK_INTERVAL_MS = 2000L;
    private long lastExitBackAt = 0L;

    private WebView webView;
    private View loadingView;
    private View errorView;
    private TextView loadingText;
    private TextView errorMessage;
    private Button retryButton;
    private ExecutorService executor;
    private ValueCallback<Uri[]> fileCallback;

    private volatile int backendPort = -1;
    private volatile String backendToken = "";
    private volatile boolean starting = false;
    private volatile boolean destroyed = false;
    private volatile boolean volumePagingEnabled = false;

    private boolean downloadInProgress = false;
    private String pendingDownloadUrl = "";
    private String pendingDownloadName = EXPORT_DEFAULT_NAME;
    private String pendingInstallPath = "";

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        webView = findViewById(R.id.web_view);
        loadingView = findViewById(R.id.loading_view);
        errorView = findViewById(R.id.error_view);
        loadingText = findViewById(R.id.loading_text);
        errorMessage = findViewById(R.id.error_message);
        retryButton = findViewById(R.id.retry_button);

        executor = Executors.newSingleThreadExecutor();
        setupWebView();
        retryButton.setOnClickListener(v -> startBackendAndLoad());
        startBackendAndLoad();
    }

    private void setupWebView() {
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowContentAccess(true);
        settings.setAllowFileAccess(false);
        settings.setUseWideViewPort(true);
        settings.setLoadWithOverviewMode(true);
        settings.setSupportMultipleWindows(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        webView.setBackgroundColor(getColor(R.color.paper));
        webView.addJavascriptInterface(new PageTurnBridge(), "ZhiyeAndroid");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return handleNavigation(request.getUrl());
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (!destroyed) {
                    loadingView.setVisibility(View.GONE);
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame() && isLocalUrl(request.getUrl())) {
                    String description = (error == null || error.getDescription() == null)
                            ? "加载失败" : error.getDescription().toString();
                    showError("页面加载失败：" + description);
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request,
                                           WebResourceResponse errorResponse) {
                if (request != null && request.isForMainFrame() && isLocalUrl(request.getUrl())) {
                    int status = errorResponse == null ? 0 : errorResponse.getStatusCode();
                    showError("页面返回错误：" + status);
                }
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                if (fileCallback != null) {
                    fileCallback.onReceiveValue(null);
                }
                fileCallback = callback;

                Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                intent.setType("*/*");
                intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                try {
                    startActivityForResult(intent, REQUEST_FILE);
                    return true;
                } catch (ActivityNotFoundException error) {
                    Log.w(TAG, "No file picker available", error);
                    fileCallback = null;
                    if (callback != null) {
                        callback.onReceiveValue(null);
                    }
                    Toast.makeText(MainActivity.this, R.string.file_picker_unavailable,
                            Toast.LENGTH_SHORT).show();
                    return true;
                }
            }
        });

        webView.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String userAgent, String contentDisposition,
                                        String mimetype, long contentLength) {
                Uri uri = Uri.parse(url);
                if (!isLocalUrl(uri)) {
                    openExternal(uri);
                    return;
                }
                beginDownload(url, contentDisposition, mimetype, null);
            }
        });
    }

    private void startBackendAndLoad() {
        if (starting || destroyed) {
            return;
        }
        starting = true;
        showLoading();

        executor.execute(() -> {
            try {
                File filesDir = getFilesDir();
                File dataDir = new File(filesDir, "data");
                File resourcesDir = new File(filesDir, "resources");
                copyStaticAssets(resourcesDir);

                String infoJson = Python.getInstance()
                        .getModule("android_entry")
                        .callAttr("start_backend",
                                dataDir.getAbsolutePath(),
                                resourcesDir.getAbsolutePath())
                        .toJava(String.class);
                JSONObject info = new JSONObject(infoJson);
                final int port = info.getInt("port");
                final String token = info.getString("token");
                waitForHealth(port);

                backendPort = port;
                backendToken = token;
                if (destroyed) {
                    return;
                }
                runOnUiThread(() -> {
                    if (destroyed) {
                        return;
                    }
                    configureCookies(port, token);
                    webView.loadUrl(versionedIndexUrl(port));
                });
            } catch (Throwable error) {
                Log.e(TAG, "Backend startup failed", error);
                if (!destroyed) {
                    final String message = describeError(error);
                    runOnUiThread(() -> {
                        if (!destroyed) {
                            showError(message);
                        }
                    });
                }
            } finally {
                starting = false;
            }
        });
    }

    private String versionedIndexUrl(int port) {
        String version = "";
        try {
            version = getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (Exception ignored) {
            // 版本名读取失败时仍返回无参数地址，不影响主页面加载。
        }
        version = version == null ? "" : Uri.encode(version);
        return "http://" + LOCAL_HOST + ":" + port + "/" + (version.isEmpty() ? "" : "?v=" + version);
    }

    private void configureCookies(int port, String token) {
        CookieManager cookies = CookieManager.getInstance();
        cookies.setAcceptCookie(true);
        cookies.setAcceptThirdPartyCookies(webView, true);
        String baseUrl = "http://" + LOCAL_HOST + ":" + port + "/";
        cookies.setCookie(baseUrl, TOKEN_COOKIE + "=" + token + "; Path=/; HttpOnly; SameSite=Lax");
        cookies.flush();
    }

    private void waitForHealth(int port) throws IOException {
        long deadline = SystemClock.uptimeMillis() + HEALTH_TIMEOUT_MS;
        IOException lastError = null;
        while (SystemClock.uptimeMillis() < deadline) {
            if (destroyed) {
                throw new IOException("已取消启动");
            }
            HttpURLConnection connection = null;
            try {
                URL url = new URL("http://" + LOCAL_HOST + ":" + port + "/api/health");
                connection = (HttpURLConnection) url.openConnection();
                connection.setConnectTimeout(1000);
                connection.setReadTimeout(1000);
                connection.setUseCaches(false);
                int status = connection.getResponseCode();
                if (status == HttpURLConnection.HTTP_OK) {
                    return;
                }
                lastError = new IOException("健康检查返回 HTTP " + status);
            } catch (IOException error) {
                lastError = error;
            } finally {
                if (connection != null) {
                    connection.disconnect();
                }
            }
            try {
                Thread.sleep(150L);
            } catch (InterruptedException error) {
                Thread.currentThread().interrupt();
                throw new IOException("启动被中断", error);
            }
        }
        throw lastError != null ? lastError : new IOException("本地服务未就绪");
    }

    private void copyStaticAssets(File resourcesDir) throws IOException {
        File staticDir = new File(new File(resourcesDir, "zhiye"), "static");
        copyAssetDirectory("zhiye/static", staticDir);
        if (!new File(staticDir, "index.html").isFile()) {
            throw new IOException("静态资源未打包：zhiye/static/index.html");
        }
    }

    private void copyAssetDirectory(String assetPath, File targetDir) throws IOException {
        String[] names = getAssets().list(assetPath);
        if (names == null) {
            names = new String[0];
        }
        if (!targetDir.exists() && !targetDir.mkdirs()) {
            throw new IOException("无法创建目录：" + targetDir);
        }
        for (String name : names) {
            String childAsset = assetPath + "/" + name;
            File child = new File(targetDir, name);
            String[] nested = getAssets().list(childAsset);
            if (nested != null && nested.length > 0) {
                copyAssetDirectory(childAsset, child);
            } else {
                copyAssetFile(childAsset, child);
            }
        }
    }

    private void copyAssetFile(String assetPath, File target) throws IOException {
        File parent = target.getParentFile();
        if (parent != null && !parent.exists() && !parent.mkdirs()) {
            throw new IOException("无法创建目录：" + parent);
        }
        try (InputStream input = getAssets().open(assetPath);
             OutputStream output = new FileOutputStream(target)) {
            byte[] buffer = new byte[16 * 1024];
            int read;
            while ((read = input.read(buffer)) != -1) {
                output.write(buffer, 0, read);
            }
        }
    }

    private boolean handleNavigation(Uri uri) {
        if (uri == null) {
            return true;
        }
        if (isLocalUrl(uri)) {
            String path = uri.getPath();
            String zipName = zipExportName(path);
            if (zipName != null) {
                beginDownload(uri.toString(), null, "application/zip", zipName);
                return true;
            }
            if (path != null && path.endsWith("/export")) {
                beginDownload(uri.toString(), null, "text/markdown", EXPORT_DEFAULT_NAME);
                return true;
            }
            return false;
        }
        String scheme = uri.getScheme();
        if ("http".equalsIgnoreCase(scheme) || "https".equalsIgnoreCase(scheme)
                || "mailto".equalsIgnoreCase(scheme) || "tel".equalsIgnoreCase(scheme)) {
            openExternal(uri);
        }
        return true;
    }

    private String zipExportName(String path) {
        if (path == null || !path.endsWith("/export.zip")) {
            return null;
        }
        if (path.startsWith("/api/notes/")) {
            return NOTES_ZIP_NAME;
        }
        if (path.startsWith("/api/mindmaps/")) {
            return MINDMAP_ZIP_NAME;
        }
        return BATCH_ZIP_NAME;
    }

    private void openExternal(Uri uri) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, uri));
        } catch (ActivityNotFoundException error) {
            Toast.makeText(this, R.string.external_link_error, Toast.LENGTH_SHORT).show();
        }
    }

    private void beginDownload(String url, String contentDisposition, String mimeType,
                               String preferredName) {
        if (downloadInProgress) {
            Toast.makeText(this, R.string.download_in_progress, Toast.LENGTH_SHORT).show();
            return;
        }
        Uri uri = Uri.parse(url);
        if (!isLocalUrl(uri)) {
            openExternal(uri);
            return;
        }

        String path = uri.getPath();
        if (preferredName == null || preferredName.trim().isEmpty()) {
            String zipName = zipExportName(path);
            if (zipName != null) {
                preferredName = zipName;
            } else if (path != null && path.endsWith("/export")) {
                preferredName = EXPORT_DEFAULT_NAME;
            }
        }

        String fileName = preferredName;
        if (fileName == null || fileName.trim().isEmpty()) {
            fileName = URLUtil.guessFileName(url, contentDisposition, mimeType);
        }
        if (fileName == null || fileName.trim().isEmpty()) {
            fileName = EXPORT_DEFAULT_NAME;
        }
        fileName = sanitizeFileName(fileName);

        String mime = normalizeMime(mimeType);
        if ("application/octet-stream".equals(mime) && path != null) {
            if (path.endsWith("/export")) {
                mime = "text/markdown";
            } else if (path.endsWith("/export.zip")) {
                mime = "application/zip";
            }
        }

        pendingDownloadUrl = url;
        pendingDownloadName = fileName;
        downloadInProgress = true;

        Intent intent = new Intent(Intent.ACTION_CREATE_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType(mime);
        intent.putExtra(Intent.EXTRA_TITLE, fileName);
        try {
            startActivityForResult(intent, REQUEST_SAVE);
        } catch (ActivityNotFoundException error) {
            downloadInProgress = false;
            Toast.makeText(this, R.string.download_save_unavailable, Toast.LENGTH_SHORT).show();
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQUEST_INSTALL_PERMISSION) {
            handleInstallPermissionResult();
            return;
        }
        if (requestCode == REQUEST_FILE) {
            deliverFileResult(resultCode, data);
            return;
        }
        if (requestCode != REQUEST_SAVE) {
            return;
        }
        if (resultCode != RESULT_OK || data == null || data.getData() == null) {
            downloadInProgress = false;
            return;
        }

        final Uri destination = data.getData();
        final String url = pendingDownloadUrl;
        final String token = backendToken;
        final String name = pendingDownloadName;
        final Context appContext = getApplicationContext();
        executor.execute(() -> {
            try {
                writeDownloadToUri(appContext, url, token, destination);
                runOnUiThread(() -> {
                    if (!destroyed) {
                        Toast.makeText(getApplicationContext(),
                                getString(R.string.download_saved, name),
                                Toast.LENGTH_SHORT).show();
                    }
                    downloadInProgress = false;
                });
            } catch (Exception error) {
                Log.w(TAG, "Download failed", error);
                final String message = describeError(error);
                runOnUiThread(() -> {
                    if (!destroyed) {
                        Toast.makeText(getApplicationContext(),
                                getString(R.string.download_failed, message),
                                Toast.LENGTH_SHORT).show();
                    }
                    downloadInProgress = false;
                });
            }
        });
    }

    private void deliverFileResult(int resultCode, Intent data) {
        ValueCallback<Uri[]> callback = fileCallback;
        fileCallback = null;
        if (callback == null) {
            return;
        }
        if (resultCode != RESULT_OK || data == null) {
            callback.onReceiveValue(null);
            return;
        }
        ArrayList<Uri> results = new ArrayList<>();
        ClipData clipData = data.getClipData();
        if (clipData != null) {
            for (int i = 0; i < clipData.getItemCount(); i++) {
                Uri uri = clipData.getItemAt(i).getUri();
                if (uri != null) {
                    results.add(uri);
                }
            }
        }
        if (results.isEmpty() && data.getData() != null) {
            results.add(data.getData());
        }
        callback.onReceiveValue(results.isEmpty() ? null : results.toArray(new Uri[0]));
    }

    private void writeDownloadToUri(Context context, String url, String token, Uri destination)
            throws IOException {
        if (!isLocalUrl(Uri.parse(url))) {
            throw new IOException("拒绝非本地下载地址");
        }
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(url).openConnection();
            connection.setConnectTimeout(15000);
            connection.setReadTimeout(60000);
            connection.setUseCaches(false);
            connection.setInstanceFollowRedirects(false);
            connection.setRequestProperty("Cookie", TOKEN_COOKIE + "=" + token);
            connection.setRequestProperty("Accept", "*/*");
            int status = connection.getResponseCode();
            if (status != HttpURLConnection.HTTP_OK) {
                throw new IOException("HTTP " + status);
            }
            try (InputStream input = connection.getInputStream();
                 OutputStream output = context.getContentResolver()
                         .openOutputStream(destination)) {
                if (output == null) {
                    throw new IOException("无法打开输出文件");
                }
                byte[] buffer = new byte[16 * 1024];
                int read;
                while ((read = input.read(buffer)) != -1) {
                    output.write(buffer, 0, read);
                }
                output.flush();
            }
        } finally {
            if (connection != null) {
                connection.disconnect();
            }
        }
    }

    private boolean isLocalUrl(Uri uri) {
        return uri != null
                && "http".equalsIgnoreCase(uri.getScheme())
                && LOCAL_HOST.equals(uri.getHost())
                && backendPort > 0
                && uri.getPort() == backendPort;
    }

    private static String normalizeMime(String mimeType) {
        if (mimeType == null) {
            return "application/octet-stream";
        }
        int semicolon = mimeType.indexOf(';');
        String mime = semicolon >= 0 ? mimeType.substring(0, semicolon) : mimeType;
        mime = mime.trim().toLowerCase(Locale.ROOT);
        return mime.isEmpty() ? "application/octet-stream" : mime;
    }

    private static String sanitizeFileName(String name) {
        String cleaned = name.replace('/', '_').replace('\\', '_').trim();
        if (cleaned.isEmpty()) {
            cleaned = EXPORT_DEFAULT_NAME;
        }
        if (cleaned.length() > MAX_FILE_NAME_LENGTH) {
            String extension = "";
            int dot = cleaned.lastIndexOf('.');
            if (dot > 0 && cleaned.length() - dot <= 10) {
                extension = cleaned.substring(dot);
            }
            cleaned = cleaned.substring(0, MAX_FILE_NAME_LENGTH - extension.length()) + extension;
        }
        return cleaned;
    }

    private String describeError(Throwable error) {
        String message = error.getMessage();
        if (message == null || message.trim().isEmpty()) {
            message = error.toString();
        }
        message = message.trim();
        if (message.length() > 1000) {
            message = message.substring(0, 1000) + "…";
        }
        return message;
    }

    private void showLoading() {
        loadingText.setText(R.string.loading);
        loadingView.setVisibility(View.VISIBLE);
        errorView.setVisibility(View.GONE);
    }

    private void showError(String message) {
        loadingView.setVisibility(View.GONE);
        errorMessage.setText(message);
        errorView.setVisibility(View.VISIBLE);
    }

    private final class PageTurnBridge {
        @JavascriptInterface
        public void setVolumePaging(boolean enabled) {
            volumePagingEnabled = enabled;
        }

        @JavascriptInterface
        public void installUpdate(final String path) {
            runOnUiThread(() -> beginInstallUpdate(path));
        }

        @JavascriptInterface
        public void openExternalUrl(final String url) {
            if (url == null) {
                return;
            }
            Uri uri = Uri.parse(url);
            String scheme = uri.getScheme();
            if (!"http".equalsIgnoreCase(scheme) && !"https".equalsIgnoreCase(scheme)) {
                return;
            }
            runOnUiThread(() -> openExternal(uri));
        }
    }

    private void beginInstallUpdate(String rawPath) {
        if (rawPath == null || rawPath.trim().isEmpty()) {
            Toast.makeText(this, "更新包不存在，请重新下载。", Toast.LENGTH_SHORT).show();
            return;
        }
        File updatesDir = new File(new File(getFilesDir(), "data"), "updates");
        File apk;
        try {
            apk = new File(rawPath).getCanonicalFile();
            File canonicalDir = updatesDir.getCanonicalFile();
            String name = apk.getName().toLowerCase(Locale.ROOT);
            if (!apk.isFile() || !canonicalDir.equals(apk.getParentFile()) || !name.endsWith(".apk")) {
                Toast.makeText(this, "更新包不存在，请重新下载。", Toast.LENGTH_SHORT).show();
                return;
            }
        } catch (IOException error) {
            Toast.makeText(this, "更新包不存在，请重新下载。", Toast.LENGTH_SHORT).show();
            return;
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                && !getPackageManager().canRequestPackageInstalls()) {
            pendingInstallPath = apk.getAbsolutePath();
            try {
                Intent intent = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        Uri.parse("package:" + getPackageName()));
                startActivityForResult(intent, REQUEST_INSTALL_PERMISSION);
            } catch (ActivityNotFoundException error) {
                pendingInstallPath = "";
                Toast.makeText(this, "无法打开系统安装权限设置。", Toast.LENGTH_SHORT).show();
            }
            return;
        }
        launchApkInstall(apk);
    }

    private void handleInstallPermissionResult() {
        String path = pendingInstallPath;
        pendingInstallPath = "";
        if (path.isEmpty() || Build.VERSION.SDK_INT < Build.VERSION_CODES.O
                || !getPackageManager().canRequestPackageInstalls()) {
            Toast.makeText(this, "需要允许“安装未知应用”才能更新知页。", Toast.LENGTH_LONG).show();
            return;
        }
        launchApkInstall(new File(path));
    }

    private void launchApkInstall(File apk) {
        Uri uri = new Uri.Builder()
                .scheme("content")
                .authority(getPackageName() + ".updatefiles")
                .appendPath(apk.getName())
                .build();
        Intent intent = new Intent(Intent.ACTION_VIEW);
        intent.setDataAndType(uri, "application/vnd.android.package-archive");
        intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
        intent.setClipData(ClipData.newRawUri("知页更新", uri));
        try {
            startActivity(intent);
        } catch (ActivityNotFoundException error) {
            Toast.makeText(this, "无法打开系统安装界面。", Toast.LENGTH_SHORT).show();
        }
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        if (event != null && volumePagingEnabled && webView != null) {
            int keyCode = event.getKeyCode();
            if (keyCode == KeyEvent.KEYCODE_VOLUME_DOWN || keyCode == KeyEvent.KEYCODE_VOLUME_UP) {
                if (event.getAction() == KeyEvent.ACTION_DOWN && event.getRepeatCount() == 0) {
                    String direction = keyCode == KeyEvent.KEYCODE_VOLUME_DOWN ? "next" : "prev";
                    webView.evaluateJavascript(
                            "window.zhiyePageTurn ? window.zhiyePageTurn('" + direction + "') : false",
                            null);
                }
                return true;
            }
        }
        return super.dispatchKeyEvent(event);
    }

    private void handleExitBack(long pressAt) {
        if (lastExitBackAt > 0L && pressAt - lastExitBackAt <= DOUBLE_BACK_INTERVAL_MS) {
            lastExitBackAt = 0L;
            finish();
            return;
        }
        lastExitBackAt = pressAt;
        Toast.makeText(this, "再按一次返回键退出知页", Toast.LENGTH_SHORT).show();
    }

    @Override
    public void onBackPressed() {
        final long pressAt = SystemClock.elapsedRealtime();
        if (webView == null) {
            handleExitBack(pressAt);
            return;
        }
        try {
            webView.evaluateJavascript(
                    "(function(){try{return window.zhiyeAndroidBack?window.zhiyeAndroidBack():false;}catch(e){return false;}})()",
                    new ValueCallback<String>() {
                        @Override
                        public void onReceiveValue(String value) {
                            if ("true".equals(value)) {
                                lastExitBackAt = 0L;
                                return;
                            }
                            if (webView != null && webView.canGoBack()) {
                                webView.goBack();
                                lastExitBackAt = 0L;
                                return;
                            }
                            handleExitBack(pressAt);
                        }
                    });
        } catch (RuntimeException error) {
            handleExitBack(pressAt);
        }
    }

    @Override
    protected void onDestroy() {
        destroyed = true;
        if (fileCallback != null) {
            fileCallback.onReceiveValue(null);
            fileCallback = null;
        }
        if (executor != null) {
            executor.shutdown();
        }
        if (webView != null) {
            webView.stopLoading();
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }
}
