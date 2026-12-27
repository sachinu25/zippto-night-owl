"""Fresh-clone check: what a judge (or Streamlit Cloud) gets from the repository alone.

Clones the committed HEAD into a temporary folder (no raw data, no .env, no local outputs) and runs:
  1. hygiene: no raw competition files, no .env / secrets, no API-key patterns, no absolute local paths
  2. pytest   (data-dependent tests must SKIP with instructions, everything else must pass)
  3. dashboard AppTest over every page (scripts/smoke_dashboard.py)
  4. AI copilot evaluation gate on the committed bundle

It uses the current Python environment (it does not build a new virtualenv), so it checks the
repository contents, not dependency resolution. Writes reports/fresh_clone_check.json.

    python scripts/verify_fresh_clone.py
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRET_RE = re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----")
LOCAL_PATH_RE = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+|/home/[a-z]+/|/Users/[A-Za-z]+/")
TEXT_EXT = {".py", ".md", ".txt", ".toml", ".json", ".dax", ".sql", ".yml", ".yaml", ".ipynb", ".cfg", ".csv"}


def run(cmd, cwd, timeout=900):
    t = time.time()
    env = {k: v for k, v in os.environ.items() if not k.startswith("ZIPPTO_") and k != "PYTHONPATH"} | {"ZIPPTO_FORCE_OFFLINE": "1"}      # no path to private data
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env,
                       encoding="utf-8", errors="replace")
    return p.returncode, p.stdout + p.stderr, round(time.time() - t, 1)


def hygiene(clone: Path) -> dict:
    files = subprocess.run(["git", "ls-files"], cwd=clone, capture_output=True, text=True).stdout.split()
    raw = [f for f in files if f.startswith("data/raw/") and not f.endswith((".md", ".py", ".gitkeep"))]
    env = [f for f in files if Path(f).name in (".env", "secrets.toml") or f.endswith(".key")]
    secrets, local = [], []
    for f in files:
        p = clone / f
        if p.suffix.lower() not in TEXT_EXT or p.stat().st_size > 5_000_000:
            continue
        s = p.read_text(encoding="utf-8", errors="ignore")
        if SECRET_RE.search(s):
            secrets.append(f)
        if f != "scripts/verify_fresh_clone.py" and LOCAL_PATH_RE.search(s):
            local.append(f)
    return dict(tracked_files=len(files), raw_data_files=raw, env_files=env, secret_patterns=secrets,
                absolute_local_paths=local, ok=not (raw or env or secrets or local))


def main() -> int:
    head = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    out = dict(commit=head, uncommitted_changes_ignored=bool(dirty), python=sys.version.split()[0])
    with tempfile.TemporaryDirectory(prefix="zno_clone_") as tmp:
        clone = Path(tmp) / "repo"
        subprocess.run(["git", "clone", "-q", str(ROOT), str(clone)], check=True)
        out["no_raw_data_in_clone"] = not any((clone / "data" / "raw").glob("*.csv"))
        out["hygiene"] = hygiene(clone)

        with ThreadPoolExecutor(4) as ex:      # independent of each other: run side by side
            tests, pages_, gate, demo = (ex.submit(run, [sys.executable, *a], clone) for a in (
                ["-m", "pytest", "-q", "-rs", "-p", "no:cacheprovider"], ["scripts/smoke_dashboard.py", "--ask"],
                ["-c", "from ai_assistant.eval_suite import gate; gate()"], ["scripts/run_demo.py"]))
        code, log, sec = tests.result()
        m = re.search(r"(\d+) passed", log)
        s = re.search(r"(\d+) skipped", log)
        f = re.search(r"(\d+) failed", log)
        out["pytest"] = dict(exit_code=code, passed=int(m.group(1)) if m else 0, skipped=int(s.group(1)) if s else 0,
                             failed=int(f.group(1)) if f else 0, failed_tests=re.findall(r"^FAILED (\S+)", log, flags=re.M),
                             seconds=sec, ok=code == 0 and bool(m))

        code, log, sec = pages_.result()
        m = re.search(r"^(\d+) of (\d+) pages checked, (\d+) with problems", log, flags=re.M)
        done, pages, bad = map(int, m.groups()) if m else (0, 0, 0)
        out["dashboard_apptest"] = dict(exit_code=code, pages_ok=done - bad, pages=pages, seconds=sec, ok=code == 0 and pages > 0 and done == pages and bad == 0)

        code, log, sec = gate.result()
        out["ai_eval_gate"] = dict(exit_code=code, tail=log.strip().splitlines()[-1:] if log.strip() else [],
                                   seconds=sec, ok=code == 0)

        code, log, sec = demo.result()
        out["synthetic_demo"] = dict(exit_code=code, checks_ok=len(re.findall(r"^ok ", log, flags=re.M)), seconds=sec, ok=code == 0)

    out["ok"] = all(out[k]["ok"] for k in ("hygiene", "pytest", "dashboard_apptest", "ai_eval_gate", "synthetic_demo")) and out["no_raw_data_in_clone"]
    (ROOT / "reports" / "fresh_clone_check.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
