"""Check the sign-up form in a real browser before a change goes live.

    uv run --with playwright python tools/check_signup_form.py            # needs Google Chrome installed
    uv run --with playwright python tools/check_signup_form.py --shots DIR  # also save a screenshot of each case

The Mapbox token only works on raindrop.odsl.co, so the browser is pointed at https://raindrop.odsl.co and handed this
folder's files instead of the live ones. The address finder's calls go to Mapbox for real. The sign-up itself is caught
before it reaches Web3Forms (nothing is emailed), and each case checks the fields that would have been sent. The
visitor-stats beacon is blocked, so a run isn't counted as a visit.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
from pathlib import Path

from playwright.sync_api import Route, sync_playwright

SITE = "https://raindrop.odsl.co"
ROOT = Path(__file__).resolve().parent.parent
FARM, EMAIL = "Form Check Farm", "form-check@example.com"
GRANTVILLE = "1800 Bass Highway, Grantville Victoria 3984"  # Victoria's address register: -38.42600, 145.50973


def near(value: str, target: float) -> bool:
    try:
        return abs(float(value) - target) < 0.0005  # about 50 m
    except ValueError:
        return False


def grantville_point(sent: dict) -> str:
    ok = near(sent["lat"], -38.42600) and near(sent["lon"], 145.50973) and sent["address"] == GRANTVILLE
    return "" if ok else "expected the Grantville address and its point"


def no_point(typed: str):
    def check(sent: dict) -> str:
        return "" if (sent["lat"], sent["lon"], sent["address"]) == ("", "", typed) else "expected it sent as typed, no point"
    return check


def typed_point(sent: dict) -> str:
    return "" if (sent["lat"], sent["lon"], sent["address"]) == ("-38.24", "145.07", "") else "expected the typed point"


# (name, the steps after the farm name and email are in, the check of what was sent, block Mapbox?)
CASES = [
    ("typed in full, Enter straight away",
     lambda p: (p.fill("#address", "1800 Bass Highway Grantville"), p.press("#address", "Enter")), grantville_point, False),
    ("typed in full, list showing, Enter without choosing",
     lambda p: (p.locator("#address").press_sequentially("1800 Bass Highway Grantville", delay=20),
                p.wait_for_selector("#address-list li"), p.press("#address", "Enter")), grantville_point, False),
    ("typed in full, Enter button clicked",
     lambda p: (p.fill("#address", "1800 bass hwy grantville 3984"), p.click(".button--enter")), grantville_point, False),
    ("chosen from the list (as before)",
     lambda p: (p.locator("#address").press_sequentially("1800 Bass Highway Gra", delay=20),
                p.wait_for_selector("#address-list li"), p.press("#address", "ArrowDown"), p.press("#address", "Enter"),
                p.wait_for_function("document.getElementById('lat').value !== ''"), p.click(".button--enter")),
     grantville_point, False),
    ("no town: not sure, sent as typed",
     lambda p: (p.fill("#address", "1800 Bass Highway"), p.press("#address", "Enter")), no_point("1800 Bass Highway"), False),
    ("only an estimated point: sent as typed",
     lambda p: (p.fill("#address", "4 Stanley Rd Grantville"), p.press("#address", "Enter")),
     no_point("4 Stanley Rd Grantville"), False),
    ("not an address: sent as typed",
     lambda p: (p.fill("#address", "the old dairy past the bridge"), p.press("#address", "Enter")),
     no_point("the old dairy past the bridge"), False),
    ("Lat and Lon typed, no address (as before)",
     lambda p: (p.fill("#lat", "-38.24"), p.fill("#lon", "145.07"), p.click(".button--enter")), typed_point, False),
    ("Mapbox down: sent as typed",
     lambda p: (p.fill("#address", "1800 Bass Highway Grantville"), p.press("#address", "Enter")),
     no_point("1800 Bass Highway Grantville"), True),
]


def local_file(route: Route) -> None:
    path = route.request.url.removeprefix(SITE).split("?")[0].split("#")[0].lstrip("/") or "index.html"
    file = (ROOT / path).resolve()
    if ROOT not in file.parents or not file.is_file():
        route.fulfill(status=404, body="not found")
        return
    route.fulfill(status=200, body=file.read_bytes(),
                  content_type=mimetypes.guess_type(file.name)[0] or "application/octet-stream")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--shots", type=Path, help="save a screenshot of each case's end state in this folder")
    args = parser.parse_args(argv)
    failed = 0
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        for i, (name, steps, check, mapbox_down) in enumerate(CASES, 1):
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            sent: list[dict] = []
            page.route(f"{SITE}/**", local_file)
            page.route("**/*cloudflareinsights.com/**", lambda r: r.abort())
            page.route("https://api.web3forms.com/**", lambda r: (
                sent.append(json.loads(r.request.post_data)),
                r.fulfill(status=200, content_type="application/json", body='{"success": true}')))
            if mapbox_down:
                page.route("https://api.mapbox.com/**", lambda r: r.abort())
            page.goto(f"{SITE}/#signup")
            page.fill("#farm-name", FARM)
            page.fill("#email", EMAIL)
            steps(page)
            try:
                page.wait_for_selector("#signup-thanks:not([hidden])", timeout=15000)
                problem = check(sent[0]) if len(sent) == 1 else f"{len(sent)} sign-ups sent"
            except Exception as e:  # the thanks never showed
                problem = f"no thanks shown ({type(e).__name__}); form says: {page.inner_text('#signup-error')!r}"
            got = {k: sent[0].get(k, "") for k in ("lat", "lon", "address")} if sent else {}
            print(f"{'FAIL' if problem else 'ok  '} {name}: {got}{f'  <- {problem}' if problem else ''}")
            failed += bool(problem)
            if args.shots:
                args.shots.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=args.shots / f"{i:02d}.png")
            page.close()
        browser.close()
    print(f"{len(CASES) - failed} of {len(CASES)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
