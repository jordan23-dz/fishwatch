package kr.fishwatch.checker;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.window.OnBackInvokedDispatcher;

import androidx.webkit.WebViewAssetLoader;

import org.json.JSONObject;

import java.io.OutputStream;

/** 앱 화면. assets/index.html 을 내장 주소(appassets.androidplatform.net)로 띄운다. */
public class MainActivity extends Activity {
    private static final String HOST = "appassets.androidplatform.net";
    private static final int REQ_SAVE_XLSX = 41;
    private static final String XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
    private WebView web;
    /** 저장 위치를 고르는 동안 들고 있는 엑셀 파일 내용 */
    private byte[] pendingXlsx;
    private int pendingCount;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        FrameLayout root = new FrameLayout(this);
        web = new WebView(this);
        root.addView(web, new FrameLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        setContentView(root);

        // 화면 끝까지 그리는(edge-to-edge) 환경에서 상태 표시줄·내비게이션 바·키보드 영역을 비운다
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                Insets i = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(i.left, i.top, i.right, i.bottom);
            } else {
                v.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                        insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            }
            return insets;
        });

        final WebViewAssetLoader loader = new WebViewAssetLoader.Builder()
                .addPathHandler("/assets/", new WebViewAssetLoader.AssetsPathHandler(this))
                .build();

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);

        web.setWebViewClient(new WebViewClient() {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                return loader.shouldInterceptRequest(request.getUrl());
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri u = request.getUrl();
                if (HOST.equals(u.getHost())) return false;
                openExternal(u);
                return true;
            }
        });
        web.addJavascriptInterface(new Bridge(this), "FW");
        web.loadUrl("https://" + HOST + "/assets/index.html");

        if (Build.VERSION.SDK_INT >= 33) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::handleBack);
        }
    }

    /** 뒤로 가기: 첫 탭이 아니면 첫 탭으로, 첫 탭이면 앱 종료 (화면 쪽 fwBack이 판단) */
    private void handleBack() {
        web.evaluateJavascript("window.fwBack ? fwBack() : false", v -> {
            if (!"true".equals(v)) finish();
        });
    }

    @SuppressWarnings("deprecation")
    @Override
    public void onBackPressed() {
        handleBack();
    }

    /** 파일 저장 창(Android 기본 '다운로드' 등 위치 선택)을 띄운다. 권한 없이 동작한다. */
    void saveXlsx(byte[] data, String name, int count) {
        pendingXlsx = data;
        pendingCount = count;
        Intent i = new Intent(Intent.ACTION_CREATE_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE);
        i.setType(XLSX_MIME);
        i.putExtra(Intent.EXTRA_TITLE, name);
        try {
            startActivityForResult(i, REQ_SAVE_XLSX);
        } catch (ActivityNotFoundException e) {
            pendingXlsx = null;
            notifyExport(false, "이 기기에서 파일 저장 창을 열 수 없습니다.");
        }
    }

    @SuppressWarnings("deprecation")
    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != REQ_SAVE_XLSX) return;
        byte[] bytes = pendingXlsx;
        pendingXlsx = null;
        if (resultCode != RESULT_OK || data == null || data.getData() == null || bytes == null) {
            notifyExport(false, "엑셀 저장을 취소했습니다.");
            return;
        }
        final Uri uri = data.getData();
        final int count = pendingCount;
        new Thread(() -> {
            boolean ok;
            String msg;
            try (OutputStream out = getContentResolver().openOutputStream(uri, "wt")) {
                if (out == null) throw new java.io.IOException("저장 위치를 열 수 없습니다");
                out.write(bytes);
                ok = true;
                msg = count + "건을 엑셀 파일로 저장했습니다.";
            } catch (Exception e) {
                ok = false;
                msg = "엑셀 파일을 저장하지 못했습니다: " + e.getMessage();
            }
            final boolean fOk = ok;
            final String fMsg = msg;
            runOnUiThread(() -> {
                if (fOk) openSaved(uri);
                notifyExport(fOk, fMsg);
            });
        }).start();
    }

    /** 저장한 파일을 엑셀·구글 시트 등 설치된 앱으로 연다 (없으면 그냥 둔다) */
    private void openSaved(Uri uri) {
        Intent v = new Intent(Intent.ACTION_VIEW);
        v.setDataAndType(uri, XLSX_MIME);
        v.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        try {
            startActivity(v);
        } catch (ActivityNotFoundException ignored) { }
    }

    private void notifyExport(boolean ok, String msg) {
        if (web == null) return;
        web.evaluateJavascript("window.fwExported && fwExported(" + ok + "," + JSONObject.quote(msg) + ")", null);
    }

    private void openExternal(Uri u) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, u));
        } catch (ActivityNotFoundException ignored) { }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (web != null) web.evaluateJavascript("window.fwResume && fwResume()", null);
    }

    @Override
    protected void onDestroy() {
        if (web != null) {
            web.destroy();
            web = null;
        }
        super.onDestroy();
    }
}
