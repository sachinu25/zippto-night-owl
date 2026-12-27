"""Capture a PNG of every dashboard page from a running Streamlit server (Chrome DevTools Protocol).

    streamlit run dashboard/app.py --server.port 8599 --server.headless true
    python scripts/capture_screenshots.py docs/screenshots            # all pages
    python scripts/capture_screenshots.py docs/screenshots cfo risk   # only file names containing these words

Three browser tabs work in parallel.

Needs Chrome or Edge (set CHROME=<path to the browser executable> if it is not in the default place) and
the `websockets` package. The browser profile is a temporary folder, deleted afterwards.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

import websockets

DEFAULTS = [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            "/usr/bin/google-chrome", "/usr/bin/chromium", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
CHROME = os.environ.get("CHROME") or next((p for p in DEFAULTS if os.path.exists(p)), None)
BASE = os.environ.get("DASHBOARD_URL", "http://localhost:8599") + "/?page="
PAGES = [("01_cfo_control_tower", "cfo"), ("02_executive_overview", "executive"), ("03_night_vs_day", "night vs"),
         ("04_city_profitability", "city"), ("05_profitability_intelligence", "profitability"),
         ("06_hourly_unit_economics", "hourly"), ("07_customer_retention", "customer behaviour"),
         ("08_customer_intelligence", "customer intelligence"), ("09_delivery", "delivery"), ("10_experiment", "experiment"),
         ("11_whatif", "what if"), ("12_forecast", "demand forecast"), ("13_data_quality", "data quality"),
         ("14_metric_definitions", "metric"), ("15_ask_the_data", "ask"),
         ("16_decision_risk", "decision risk"), ("17_risk_monitor", "risk monitor"),
         ("18_demand_capacity", "demand capacity"), ("19_margin_drivers", "margin"),
         ("20_experiment_robustness", "experiment"), ("21_churn", "customer intelligence"), ("22_forecast_trust", "demand forecast")]
ASK = "Why are night orders unprofitable?"
# before the picture is taken: click the element with this text, or scroll this heading to the top
CLICK = {"15_ask_the_data": ASK, "20_experiment_robustness": "Could it be wrong?"}
SCROLL = {"21_churn": "Churn: can we see it coming", "22_forecast_trust": "How far can this forecast"}


READY = ("!!document.querySelector('h1') && !document.querySelector('[data-testid=\"stStatusWidget\"]') "
         "&& !document.querySelector('[data-testid=\"stSkeleton\"]') && !document.querySelector('[data-stale=\"true\"]') "
         "&& [...document.querySelectorAll('[data-testid=\"stPlotlyChart\"]')].every(c => !c.offsetParent || c.querySelector('.main-svg .xy, .main-svg .bg'))")   # visible charts are drawn


async def shoot(out: str, only: list[str], port: int = 9333, tabs: int = 3) -> None:
    queue = [p for p in PAGES if not only or any(o in p[0] for o in only)]

    def new_tab():
        req = urllib.request.Request(f"http://127.0.0.1:{port}/json/new?about:blank", method="PUT")
        return json.loads(urllib.request.urlopen(req).read())["webSocketDebuggerUrl"]

    urls = [new_tab() for _ in range(min(tabs, len(queue)))]
    await asyncio.gather(*(worker(u, queue, out) for u in urls))


async def worker(url: str, queue: list, out: str) -> None:
    ws = await websockets.connect(url, max_size=200_000_000)
    mid = 0

    async def cmd(method, **params):
        nonlocal mid
        mid += 1
        await ws.send(json.dumps({"id": mid, "method": method, "params": params}))
        while True:
            m = json.loads(await ws.recv())
            if m.get("id") == mid:
                return m.get("result", {})

    await cmd("Emulation.setDeviceMetricsOverride", width=1600, height=1800, deviceScaleFactor=1, mobile=False)
    async def settle(timeout=60):
        """Wait until Streamlit is idle in three checks in a row, then let charts finish drawing."""
        t0, ok = time.time(), 0
        while ok < 3:
            if time.time() - t0 > timeout:
                raise TimeoutError("page did not become idle")
            await asyncio.sleep(0.4)
            v = await cmd("Runtime.evaluate", expression=READY, returnByValue=True)
            ok = ok + 1 if v.get("result", {}).get("value") else 0
        await asyncio.sleep(1.0)

    while queue:
        name, q = queue.pop(0)
        await cmd("Page.navigate", url=BASE + q.replace(" ", "%20"))
        await settle()
        if name in CLICK:
            r = await cmd("Runtime.evaluate", returnByValue=True, expression=(
                f"(()=>{{const e=[...document.querySelectorAll('button,[role=tab]')].find(b=>b.innerText.includes({json.dumps(CLICK[name])}));"
                "if(!e)return null;e.scrollIntoView({block:'center'});const q=e.getBoundingClientRect();return [q.x+q.width/2,q.y+q.height/2]})()"))
            x, y = r["result"]["value"]                                  # a real mouse click: tabs ignore scripted ones
            for kind in ("mousePressed", "mouseReleased"):
                await cmd("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)
            await asyncio.sleep(1)
            await settle()
        if name in SCROLL:
            await cmd("Runtime.evaluate", expression=f"[...document.querySelectorAll('h3')].find(h=>h.innerText.includes({json.dumps(SCROLL[name])}))?.scrollIntoView()")
            await asyncio.sleep(1)
        r = await cmd("Page.captureScreenshot", format="png")
        with open(os.path.join(out, name + ".png"), "wb") as fh:
            fh.write(base64.b64decode(r["data"]))
        print("saved", name)


if __name__ == "__main__":
    if not CHROME:
        sys.exit("Chrome/Edge not found: set CHROME to the browser executable")
    out = sys.argv[1] if len(sys.argv) > 1 else "docs/screenshots"
    os.makedirs(out, exist_ok=True)
    prof = tempfile.mkdtemp(prefix="zno_chrome_")
    p = subprocess.Popen([CHROME, "--headless=new", "--remote-debugging-port=9333", "--disable-gpu", "--hide-scrollbars",
                          f"--user-data-dir={prof}", "--window-size=1600,1800", "about:blank"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(3)
        asyncio.run(shoot(out, sys.argv[2:]))
    finally:
        p.terminate()
        time.sleep(1)
        shutil.rmtree(prof, ignore_errors=True)
