#!/usr/bin/env python3
"""T10 and T11: drive both live modes in a real Chrome. Needs `playwright` and Chrome.

Software rendering works but is slow, so this checks behaviour, not frame rate.
"""
import os, pathlib, subprocess, sys, time, urllib.request
import cv2, numpy as np
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "out"
TOKEN = "end-to-end-test-token"
PORT = 8099
URL = f"http://127.0.0.1:{PORT}/"
CHROME = ["--enable-unsafe-webgpu", "--enable-features=Vulkan", "--use-webgpu-adapter=swiftshader",
          "--ignore-gpu-blocklist"]


def shot(page, name):
    # Headless Chrome cannot screenshot a WebGPU canvas without a real GPU; the app can save its own.
    with page.expect_download(timeout=120_000) as d:
        page.get_by_role("button", name="Save still").click()
    d.value.save_as(OUT / f"{name}.png")
    return cv2.imread(str(OUT / f"{name}.png")).astype(float)


def check(ok, text):
    print(("ok    " if ok else "FAIL  ") + text)
    if not ok:
        sys.exit(1)


def settled(page, name):
    """Wait until the picture stops changing: software rendering lags by several frames."""
    last = shot(page, name)
    for _ in range(40):
        page.wait_for_timeout(2500)
        now = shot(page, name)
        if np.abs(now - last).mean() < 0.35:
            return now
        last = now
    check(False, f"{name}: the picture never settled")


def exercise(page, mode):
    page.wait_for_function("document.querySelector('#stats').textContent.includes('fps')", timeout=120_000)
    page.uncheck("#idle")
    page.get_by_role("button", name="Neutral").click()
    calm = settled(page, f"{mode}-neutral")
    check(calm.std() > 12, f"{mode}: the picture is not blank (contrast {calm.std():.1f})")
    page.get_by_role("button", name="Surprise").click()
    page.wait_for_timeout(8000)
    face = settled(page, f"{mode}-surprise")
    h, w = face.shape[:2]
    middle = np.s_[int(h * .25):int(h * .75), int(w * .35):int(w * .65)]
    diff = np.abs(face - calm)[middle].mean()
    check(diff > 1.5, f"{mode}: an expression changes the face (mean change {diff:.1f})")
    page.get_by_role("button", name="Neutral").click()
    page.wait_for_timeout(8000)
    back = np.abs(settled(page, f"{mode}-neutral") - calm)[middle].mean()
    check(back < diff / 4, f"{mode}: the face returns to neutral (mean change {back:.1f})")
    print("      " + page.locator("#stats").inner_text())


def main():
    OUT.mkdir(exist_ok=True)
    env = dict(os.environ, SINEW_LISTEN=f"127.0.0.1:{PORT}", SINEW_TOKEN=TOKEN, SINEW_MAX_SESSIONS="1",
               SINEW_WIDTH="320", SINEW_HEIGHT="240", SINEW_FPS="10")
    server = subprocess.Popen([ROOT / "target/release/sinew-stream"], cwd=ROOT, env=env)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(URL + "healthz", timeout=1)
                break
            except OSError:
                time.sleep(0.2)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel=None, executable_path=os.environ.get("CHROME", "/usr/bin/google-chrome"), args=CHROME)
            page = browser.new_page(viewport=dict(width=1000, height=600))
            problems = []
            page.on("pageerror", lambda e: problems.append(str(e)))
            page.on("console", lambda m: problems.append(m.text) if m.type in ("error", "warning") else None)

            page.goto(URL)
            exercise(page, "browser")
            page.screenshot(path=OUT / "page.png")

            page.get_by_text("Server GPU").click()
            page.wait_for_function("document.querySelector('#status').textContent.includes('token')", timeout=20_000)
            check(True, "server: a missing token is refused")
            page.fill("#token", TOKEN)
            page.get_by_role("button", name="Connect").click()
            exercise(page, "server")

            page.get_by_text("This device").click()
            page.wait_for_function("document.querySelector('#stats').textContent.includes('simulation')", timeout=120_000)
            check(True, "switching back to the browser renderer works")
            check(not problems, f"no console errors {problems[:3]}")
            browser.close()
    finally:
        server.terminate()
        server.wait()


if __name__ == "__main__":
    main()
