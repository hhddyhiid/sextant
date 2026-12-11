"""Re-take the README screenshots from the deployed site.

    python3 ops/shots.py

One investigation of the demo token, captured at five moments: the ticket, the full run,
the verdict, the memo's claims, and the evidence table.
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "docs" / "screenshots"
BASE = "https://check.amerb.com/sextant"
MINT = "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm"   # dogwifhat


def main() -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chromium", args=["--no-sandbox"])
        page = browser.new_context(viewport={"width": 1440, "height": 900}).new_page()
        page.goto(BASE + "/", wait_until="networkidle", timeout=120000)
        page.wait_for_timeout(500)
        page.fill("#mint", MINT)
        page.wait_for_timeout(300)
        page.screenshot(path=str(SHOTS / "1-home.png"))
        page.click("#go")
        page.wait_for_selector(".step", timeout=90000)
        page.wait_for_selector("#memo", timeout=180000)
        page.wait_for_timeout(800)
        page.screenshot(path=str(SHOTS / "2-run.png"), full_page=True)
        page.locator("#verdict").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        page.screenshot(path=str(SHOTS / "3-verdict.png"))
        page.locator(".claims").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        page.screenshot(path=str(SHOTS / "4-memo.png"))
        page.locator(".evidence-block").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        page.screenshot(path=str(SHOTS / "5-evidence.png"))
        print("verdict:", page.locator("#verdict").inner_text()[:200].replace("\n", " | "))
        browser.close()


if __name__ == "__main__":
    sys.exit(main())
