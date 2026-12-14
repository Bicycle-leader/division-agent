package kr.landqa.mobile;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;
import android.window.OnBackInvokedDispatcher;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

public final class MainActivity extends Activity {
    private static final String APP_HOST = "division-agent.vercel.app";
    private static final String APP_URL = "https://" + APP_HOST + "/";
    private static final int BACKGROUND = Color.rgb(243, 246, 250);

    private WebView browser;
    private FrameLayout loadingError;
    private ProgressBar progress;
    private String pdfLinkScript;
    private String retryUrl = APP_URL;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(BACKGROUND);
        browser = new WebView(this);
        browser.setBackgroundColor(BACKGROUND);
        root.addView(browser, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));

        progress = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progress.setMax(100);
        FrameLayout.LayoutParams progressLayout = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(3), Gravity.TOP);
        root.addView(progress, progressLayout);

        loadingError = createErrorView();
        root.addView(loadingError);
        configureBrowser();
        setContentView(root);

        if (Build.VERSION.SDK_INT >= 33) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::back);
        }
        if (state == null || browser.restoreState(state) == null) {
            browser.loadUrl(APP_URL);
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void configureBrowser() {
        WebSettings settings = browser.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setSupportMultipleWindows(false);
        settings.setJavaScriptCanOpenWindowsAutomatically(false);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);

        browser.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri url = request.getUrl();
                boolean internal = isAppOrigin(url);
                boolean pdf = isHostedPdf(url);
                if (internal && !pdf) {
                    return false;
                }
                if (request.isForMainFrame() && request.hasGesture() && isHttps(url)) {
                    openBrowser(url);
                }
                return true;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (isAppOrigin(Uri.parse(url))) {
                    if (pdfLinkScript == null) {
                        pdfLinkScript = readPdfLinkScript();
                    }
                    if (!pdfLinkScript.isEmpty()) {
                        view.evaluateJavascript(pdfLinkScript, null);
                    }
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request,
                                        android.webkit.WebResourceError error) {
                showMainFrameError(request);
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request,
                                            WebResourceResponse response) {
                showMainFrameError(request);
            }
        });

        browser.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView view, int value) {
                progress.setProgress(value);
                progress.setVisibility(value < 100 && loadingError.getVisibility() != View.VISIBLE
                        ? View.VISIBLE : View.GONE);
            }
        });
    }

    private static boolean isHttps(Uri url) {
        return "https".equalsIgnoreCase(url.getScheme()) && url.getHost() != null
                && url.getUserInfo() == null && (url.getPort() == -1 || url.getPort() == 443);
    }

    private static boolean isAppOrigin(Uri url) {
        return isHttps(url) && APP_HOST.equalsIgnoreCase(url.getHost());
    }

    private static boolean isHostedPdf(Uri url) {
        return isAppOrigin(url) && "/api/decision-original".equals(url.getPath())
                && "pdf".equals(url.getQueryParameter("format"));
    }

    private void openBrowser(Uri url) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, url).addCategory(Intent.CATEGORY_BROWSABLE));
        } catch (ActivityNotFoundException ignored) {
            Toast.makeText(this, R.string.no_browser, Toast.LENGTH_LONG).show();
        }
    }

    private void showMainFrameError(WebResourceRequest request) {
        if (request.isForMainFrame() && isAppOrigin(request.getUrl())) {
            retryUrl = request.getUrl().toString();
            loadingError.setVisibility(View.VISIBLE);
            progress.setVisibility(View.GONE);
        }
    }

    private FrameLayout createErrorView() {
        FrameLayout overlay = new FrameLayout(this);
        overlay.setBackgroundColor(BACKGROUND);
        overlay.setVisibility(View.GONE);

        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setGravity(Gravity.CENTER);
        panel.setPadding(dp(24), dp(24), dp(24), dp(24));
        overlay.addView(panel, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.CENTER));

        TextView message = new TextView(this);
        message.setText(R.string.load_error);
        message.setTextSize(16);
        message.setGravity(Gravity.CENTER);
        panel.addView(message);

        Button retry = new Button(this);
        retry.setText(R.string.retry);
        retry.setOnClickListener(view -> {
            loadingError.setVisibility(View.GONE);
            progress.setVisibility(View.VISIBLE);
            browser.loadUrl(retryUrl);
        });
        panel.addView(retry);
        return overlay;
    }

    private String readPdfLinkScript() {
        try (InputStream source = getResources().openRawResource(R.raw.pdf_links);
             ByteArrayOutputStream result = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[1024];
            int count;
            while ((count = source.read(buffer)) != -1) {
                result.write(buffer, 0, count);
            }
            return new String(result.toByteArray(), StandardCharsets.UTF_8);
        } catch (IOException ignored) {
            return "";
        }
    }

    private int dp(int value) {
        return Math.round(value * getResources().getDisplayMetrics().density);
    }

    private void back() {
        if (browser.canGoBack()) {
            loadingError.setVisibility(View.GONE);
            browser.goBack();
        } else {
            finish();
        }
    }

    @Override
    public void onBackPressed() {
        back();
    }

    @Override
    protected void onSaveInstanceState(Bundle state) {
        browser.saveState(state);
        super.onSaveInstanceState(state);
    }

    @Override
    protected void onDestroy() {
        browser.stopLoading();
        ViewGroup parent = (ViewGroup) browser.getParent();
        if (parent != null) {
            parent.removeView(browser);
        }
        browser.destroy();
        super.onDestroy();
    }
}
