"""Regression checks for the in-app back button and Android hardware back handling.

These tests are static checks over the shipped front-end and native sources. The
runtime browser flows (view history, scroll restoration, modal/panel/ink/vocab
back handling) are verified separately with Playwright; the Android Activity is
compiled by the Android build but has not been run on a physical device or
emulator in this environment.
"""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "zhiye" / "static"


def _read(path):
    return path.read_text(encoding="utf-8")


def test_web_back_button_and_navigation_history():
    html = _read(STATIC / "index.html")
    app = _read(STATIC / "app.js")
    css = _read(STATIC / "styles.css")

    # The button sits outside the horizontally scrolling mobile nav so it stays visible.
    back_pos = html.index('id="nav-back"')
    nav_pos = html.index('<nav class="nav"')
    button_pos = html.rindex("<button", 0, back_pos)
    assert back_pos < nav_pos
    nav_section = html[button_pos:nav_pos]
    assert 'class="nav-item nav-back"' in nav_section
    assert 'aria-label="返回上一步"' in nav_section
    assert "disabled" in nav_section
    assert 'href="#i-arrow-left"' in nav_section

    reader_back_line = next(line for line in html.splitlines() if 'id="reader-back"' in line)
    assert "返回上一步" in reader_back_line
    assert "返回书架" not in reader_back_line

    for needle in [
        "navHistory",
        "var NAV_HISTORY_LIMIT = 50",
        "function currentNavSnapshot()",
        "function updateNavBackButton()",
        "function restoreNavSnapshot(",
        "function navigateBack()",
        "window.zhiyeAndroidBack = function",
        "updateNavBackButton();",
        "options.fromHistory",
        "state.navHistory.push(",
    ]:
        assert needle in app, needle

    # The priority order is part of the behavior: overlays and review mode close
    # before the page history is popped.
    back_body = app[app.index("function navigateBack()"):app.index("window.zhiyeAndroidBack")]
    markers = [
        "modalStack",
        "annotationPanelOpen()",
        "selection-toolbar",
        "setInkMode(false)",
        "vocabExitReview()",
        "state.navHistory.length",
        "restoreNavSnapshot(",
    ]
    positions = [back_body.index(marker) for marker in markers]
    assert positions == sorted(positions), (markers, positions)

    assert "state.navHistory.length === 0" in app
    assert ".nav-back:disabled" in css
    assert "pointer-events: none" in css


def test_android_back_key_goes_back_or_requires_double_press():
    java = _read(ROOT / "android" / "app" / "src" / "main" / "java" / "com" / "zhiye" / "app" / "MainActivity.java")

    assert "super.onBackPressed" not in java
    assert "DOUBLE_BACK_INTERVAL_MS = 2000L" in java
    assert "android.os.SystemClock" in java
    assert "android.webkit.ValueCallback" in java
    assert "android.widget.Toast" in java

    handle_start = java.index("private void handleExitBack(long pressAt)")
    handle_end = java.index("public void onBackPressed()", handle_start)
    handle = java[handle_start:handle_end]
    assert "finish();" in handle
    assert "pressAt - lastExitBackAt <= DOUBLE_BACK_INTERVAL_MS" in handle
    assert 'Toast.makeText(this, "再按一次返回键退出知页", Toast.LENGTH_SHORT).show();' in handle

    back_start = java.index("public void onBackPressed()")
    back_end = java.index("protected void onDestroy()", back_start)
    on_back = java[back_start:back_end]
    assert "SystemClock.elapsedRealtime()" in on_back
    assert "window.zhiyeAndroidBack" in on_back
    assert "evaluateJavascript(" in on_back
    assert "webView.canGoBack()" in on_back
    assert on_back.index("window.zhiyeAndroidBack") < on_back.index("webView.canGoBack()")
    go_back_pos = on_back.index("webView.canGoBack()")
    assert go_back_pos < on_back.index("handleExitBack(pressAt)", go_back_pos)


def test_android_manifest_keeps_legacy_back_callback():
    manifest = _read(ROOT / "android" / "app" / "src" / "main" / "AndroidManifest.xml")
    assert 'android:enableOnBackInvokedCallback="false"' in manifest
