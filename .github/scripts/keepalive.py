"""Streamlit Community Cloud 깨우기·슬립 방지 — 실제 브라우저로 접속해 앱 화면이 뜰 때까지 확인한다.

- 앱이 자고 있으면 'Yes, get this app back up!' 을 누른다. 이 버튼은 자바스크립트로 늦게 그려지므로
  페이지를 연 직후 한 번만 찾으면 놓친다(예전 워크플로가 실패하던 원인) — 앱이 뜰 때까지 반복해서 찾는다.
- Streamlit Cloud 는 앱을 iframe 안에 그린다. 모든 프레임에서 Streamlit 본문(stMainBlockContainer)에
  내용이 그려졌는지 본다. APP_MARKER(정규식)를 주면 그 문구까지 확인한다.
- 플랫폼의 'Oh no. Error running app' 화면은 기다려도 돌아오지 않으므로 바로 실패로 알린다(Reboot 필요).
- 앱 화면이 뜨면 잠시 세션을 유지해 방문으로 기록되게 한다.

실행: APP_URL=https://xxx.streamlit.app [APP_MARKER=정규식] python .github/scripts/keepalive.py
"""
import os
import re
import sys
import time

from playwright.sync_api import Error, sync_playwright

URL = os.environ["APP_URL"]
MARKER = re.compile(os.environ["APP_MARKER"]) if os.environ.get("APP_MARKER") else None
DEADLINE = time.time() + int(os.environ.get("WAIT_SECONDS", "420"))
WAKE = re.compile(r"get this app back up|wake", re.I)
CRASH = re.compile(r"Error running app")
APP_TEXT = """() => { const m = document.querySelector('[data-testid="stMainBlockContainer"], .block-container');
  return m ? m.innerText : ''; }"""


def app_text(page) -> str:
    out = []
    for f in page.frames:
        try:
            out.append(f.evaluate(APP_TEXT))
        except Error:
            continue
    return "\n".join(t for t in out if t)


def crashed(page) -> bool:
    for f in page.frames:
        try:
            if CRASH.search(f.evaluate("() => document.body ? document.body.innerText : ''")):
                return True
        except Error:
            continue
    return False


def click_wake(page) -> bool:
    for f in page.frames:
        btn = f.get_by_role("button", name=WAKE)
        try:
            if btn.count() and btn.first.is_visible():
                btn.first.click()
                return True
        except Error:
            continue
    return False


def finish(browser, page, code: int, msg: str) -> None:
    page.screenshot(path="keepalive.png" if code == 0 else "keepalive-timeout.png")
    browser.close()
    print(msg, flush=True)
    sys.exit(code)


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    print("Opening", URL, flush=True)
    page.goto(URL, wait_until="domcontentloaded", timeout=120_000)
    woke = False
    while time.time() < DEADLINE:
        text = app_text(page)
        if len(text.strip()) > 20 and (MARKER is None or MARKER.search(text)):
            page.wait_for_timeout(15_000)
            finish(browser, page, 0, "App is up" + (" (woken from sleep)" if woke else ""))
        if crashed(page):
            finish(browser, page, 1, "::error::app crashed ('Error running app') - reboot it from share.streamlit.io")
        if click_wake(page):
            woke = True
            print("App was sleeping - clicked the wake button", flush=True)
            page.wait_for_timeout(10_000)
            continue
        page.wait_for_timeout(5_000)
    finish(browser, page, 1, "::error::app did not come up in time")
