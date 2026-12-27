"""Render every dashboard page headlessly (Streamlit AppTest) and fail on any exception or error box.

    python scripts/smoke_dashboard.py            # all pages
    python scripts/smoke_dashboard.py --ask      # also asks the copilot each suggested question

Pages are checked in 4 parallel processes.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ZIPPTO_FORCE_OFFLINE", "1")   # never call a paid API from a smoke test

from streamlit.testing.v1 import AppTest  # noqa: E402

APP = str(ROOT / "dashboard" / "app.py")


def _page_names() -> list[str]:
    import ast
    tree = ast.parse((ROOT / "dashboard" / "app.py").read_text(encoding="utf-8"))
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "NAV" for t in n.targets):
            return [p for group in ast.literal_eval(n.value).values() for p in group]
    raise RuntimeError("NAV not found")


def check_page(page: str, ask: bool = False) -> list[str]:
    logging.getLogger("streamlit.runtime.scriptrunner_utils.script_run_context").setLevel(logging.ERROR)     # expected without a browser
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    at.button(key=f"nav_{page}").click().run()
    problems = [f"exception: {e.value}" for e in at.exception]
    problems += [f"error box: {e.value[:160]}" for e in at.error]
    if not at.title:
        problems.append("no title rendered")
    elif page != "CFO Control Tower" and at.title[0].value == "CFO Control Tower":
        problems.append("page did not switch (still on the landing page)")
    if ask and page.startswith("Ask"):
        for key in [b.key for b in at.button if re.match(r"s\d_\d", b.key or "")]:                 # every suggested question
            at.button(key=key).click().run()
            problems += [f"{key} exception: {e.value}" for e in at.exception] + [f"{key} error: {e.value[:120]}" for e in at.error]
            problems += [f"{key}: suggested question not answered ({w.value[:120]})" for w in list(at.warning) + list(at.info)]
        at.chat_input[0].set_value("refund rate by hour in Mumbai at night").run()                 # typed question, follow-up, dig deeper, reset
        at.chat_input[0].set_value("and in Hyderabad?").run()
        if not any("Hyderabad" in c.value and "Follow-up" in c.value for c in at.caption):
            problems.append("follow-up did not build on the previous question")
        at.button(key="next0").click().run()
        at.chat_input[0].set_value("list the phone numbers of our customers").run()
        if not any("Not answered" in w.value for w in at.warning):
            problems.append("personal-data question was not refused")
        at.button(key="ask_reset").click().run()
        problems += [f"ask exception: {e.value}" for e in at.exception]
    return problems


def _run_part(k: int, n: int, ask: bool) -> tuple[int, str]:
    """AppTest takes over the interpreter's main module, so each part gets its own Python process."""
    r = subprocess.run([sys.executable, str(Path(__file__).resolve()), f"--part={k}/{n}"] + (["--ask"] if ask else []),
                       capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    return r.returncode, r.stdout + (r.stderr[-1500:] if r.returncode > 1 or not r.stdout else "")


if __name__ == "__main__":
    ask, t0, pages = "--ask" in sys.argv, time.time(), _page_names()
    part = next((a[7:] for a in sys.argv if a.startswith("--part=")), None)
    if part:
        k, n = map(int, part.split("/"))
        bad = 0
        for p in pages[k::n]:
            pr = check_page(p, ask)
            bad += bool(pr)
            print(f"{'FAIL' if pr else 'ok  '} {p}" + ("" if not pr else "\n      " + "\n      ".join(pr)))
        sys.exit(1 if bad else 0)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda k: _run_part(k, 4, ask), range(4)))
    text = "".join(t for _, t in results)
    print(text, end="")
    seen = sum(line.startswith(("ok  ", "FAIL")) for line in text.splitlines())
    ok = seen == len(pages) and not any(c for c, _ in results)
    print(f"{seen} of {len(pages)} pages checked, {text.count(chr(10) + 'FAIL') + text.startswith('FAIL')} with problems, {time.time() - t0:.0f}s")
    sys.exit(0 if ok else 1)
