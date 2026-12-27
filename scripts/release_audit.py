"""Release audit: is anything private or restricted in ANY version of ANY file, in any commit?

    python scripts/release_audit.py                                # what everyone can run, also in CI (needs the full history)
    python scripts/release_audit.py --raw <folder with raw csv>    # also compares with every real id of the competition data
    python scripts/release_audit.py --words name,mail,...          # also searches for private words, which are not printed

Install requirements-dev.txt first. Every blob of every commit is decoded (text, Parquet, PDF, slides, notebooks, image metadata) and searched for ids in the format of
the competition data, e-mail addresses, keys, local folders, and tables with one row per order or customer. Commit messages and
author fields are searched too. Pictures are not read as text; screenshots were checked by eye.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import subprocess
import sys
import zipfile

from collections import Counter
from pathlib import Path

import pandas as pd
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
RULES = {
    "customer id": re.compile(r"(?<![A-Za-z0-9-])C0\d{5}(?!\d)"),
    "order id": re.compile(r"(?<![A-Za-z0-9-])O0\d{6}(?!\d)"),
    "rider id": re.compile(r"(?<![A-Za-z0-9])R(?:BEN|MUM|GUR|HYD)\d{3}(?!\d)"),
    "e-mail address": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"),
    "key or password": re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|AIza[0-9A-Za-z_-]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "local folder": re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+\w+|/home/(?!appuser|adminuser|runner)[a-z]\w+/|/Users/[A-Za-z]\w+/"),
}
ALLOWED = re.compile(r"^noreply@anthropic\.com$")
ID_COLUMNS = {"customer_id", "order_id", "parent_order_id", "refund_id", "rider_id", "raw_row_id", "created_at", "order_ts_ist", "signup_date", "assigned_at", "ts", "timestamp", "customer_code", "phone", "email"}
FORBIDDEN_FILES = re.compile(r"^data/(?!README\.md$)|^powerbi/data/|^demo_output/|(^|/)(orders|experiment_users|customer_features|night_segments)\.(parquet|csv)$|top_customers|"
                             r"\.(duckdb|pbix|pem|key|p12|zip|sqlite|xlsx)$|id_key|(^|/)\.env(?!\.example$)(\.|$)|secrets\.toml$|\.log$|\.pyc$|(^|/)(__pycache__|\.ipynb_checkpoints|\.pytest_cache)/")
NOT_IDS = {"C_TEST_QA"}                                             # the dataset's marker for QA traffic; the cleaning rule needs it and it is nobody's id


def git(*args, **kw):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, check=True, **kw).stdout


def decode(name: str, data: bytes) -> tuple[str, list[str]]:
    """Searchable text of a file, and the column names if it is a table."""
    ext = name.rsplit(".", 1)[-1].lower()
    if ext == "parquet":
        d = pd.read_parquet(io.BytesIO(data))
        return " ".join([*map(str, d.columns), *(str(v) for c in d if d[c].dtype.kind not in "fiub" for v in d[c].astype(str).unique())]), list(d.columns)
    if ext == "pdf":
        import pypdfium2  # missing reader must fail the audit
        doc = pypdfium2.PdfDocument(data)
        return " ".join([doc[i].get_textpage().get_text_range() for i in range(len(doc))] + [str(v) for v in doc.get_metadata_dict().values()]), []
    if ext in ("pptx", "xlsx", "zip", "docx"):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            parts = []
            for n in z.namelist():
                content = z.read(n)
                if n.endswith(".bin"):
                    value = content.decode("utf-16-le", "ignore") + " " + content.decode("latin1")
                else:
                    value, _ = decode(n, content)
                parts.extend([n, value])
            return " ".join(parts), []
    if ext in ("png", "jpg", "jpeg"):
        with Image.open(io.BytesIO(data)) as image:
            image.load()
            return str(image.info) + " " + str(dict(image.getexif())), []
    text = data.decode("utf-8-sig")
    return text, (re.split(r"[,;\t]", text.split("\n", 1)[0].strip().replace('"', "")) if ext == "csv" else [])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw"), ap.add_argument("--words", default="")
    ap.add_argument("--output", type=Path, default=ROOT / "reports" / "release_audit.json")
    a = ap.parse_args()
    known, words = {}, [re.compile(re.escape(w), re.I) for w in a.words.split(",") if w]
    if a.raw:
        o = pd.read_csv(Path(a.raw) / "orders.csv", dtype=str, usecols=["order_id", "customer_id", "rider_id"])
        known = {"real customer id": set(o.customer_id.dropna()) | set(pd.read_csv(Path(a.raw) / "customers.csv", dtype=str).customer_id), "real order id": set(o.order_id.dropna()),
                 "real rider id": set(o.rider_id.dropna()) | set(pd.read_csv(Path(a.raw) / "riders.csv", dtype=str).rider_id)}
        known["real customer id"].update(pd.read_csv(Path(a.raw) / "experiment_assignment.csv", dtype=str).customer_id)
        known = {k: v - NOT_IDS for k, v in known.items()}
    if git("rev-parse", "--is-shallow-repository", text=True).strip() == "true":
        sys.exit("this clone has only part of the history; fetch all of it first")

    # rev-list --objects records only one name for a blob shared by several files.
    # Walk every distinct tree so a rename or a duplicate cannot hide a forbidden path.
    paths: dict[str, set] = {}
    trees = set(git("log", "--all", "--format=%T").splitlines())
    for tree in sorted(trees):
        for entry in git("ls-tree", "-rz", tree.decode()).split(b"\0"):
            if not entry:
                continue
            meta, name = entry.split(b"\t", 1)
            mode, kind, h = meta.split()
            if kind != b"blob" or mode not in (b"100644", b"100755"):
                sys.exit("Unexpected file type in history")
            paths.setdefault(h.decode(), set()).add(name.decode("utf-8"))
    blobs = list(paths)
    problems, unread = [], []
    p = subprocess.Popen(["git", "-C", str(ROOT), "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    for h in blobs:
        p.stdin.write((h + "\n").encode()); p.stdin.flush()
        data = p.stdout.read(int(p.stdout.readline().split()[2])); p.stdout.read(1)
        for name in sorted(paths[h]):
            try:
                text, cols = decode(name, data)
            except Exception as e:                                  # a file that cannot be read counts as a problem, not as clean
                unread.append(f"{name}: {type(e).__name__}")
                continue
            text = name + "\n" + text
            for rule, pat in RULES.items():
                hits = {m for m in pat.findall(text) if not ALLOWED.search(m)}
                if hits:
                    problems.append(dict(file=name, version=h[:8], rule=rule, count=len(hits)))
            if known:
                tokens = set(re.findall(r"[A-Za-z0-9_-]{4,}", text)) | set(re.findall(r"[A-Za-z0-9]{4,}", text))
                problems += [dict(file=name, version=h[:8], rule=k, count=len(tokens & v)) for k, v in known.items() if tokens & v]
            problems += [dict(file=name, version=h[:8], rule="private word", count=1) for w in words if w.search(text) or w.search(name)]
            if ID_COLUMNS & set(cols):
                problems.append(dict(file=name, version=h[:8], rule="table with a row-level column", count=len(ID_COLUMNS & set(cols))))
            if FORBIDDEN_FILES.search(name):
                problems.append(dict(file=name, version=h[:8], rule="file that must not be published", count=1))
    p.stdin.close(); p.wait()
    log = git("log", "--all", "--format=%an%n%ae%n%cn%n%ce%n%B", text=True, encoding="utf-8")
    log += git("for-each-ref", "--format=%(refname) %(taggername) %(taggeremail) %(contents)", text=True, encoding="utf-8")
    if known:
        tokens = set(re.findall(r"[A-Za-z0-9_-]{4,}", log)) | set(re.findall(r"[A-Za-z0-9]{4,}", log))
        problems += [dict(file="(Git metadata)", version="", rule=k, count=len(tokens & v)) for k, v in known.items() if tokens & v]
    # GitHub's public no-reply identity is valid only for the owner's Git attribution.
    owner_alias = re.compile(r"^170991579\+sachinu25@users\.noreply\.github\.com$")
    for rule, pat in RULES.items():
        hits = {m for m in pat.findall(log) if not ALLOWED.search(m) and not owner_alias.fullmatch(m)}
        problems += [dict(file="(commit messages and authors)", version="", rule=rule, count=len(hits))] if hits else []
    problems += [dict(file="(commit messages and authors)", version="", rule="private word", count=1) for w in words if w.search(log)]
    commits = git("rev-list", "--all", text=True).split()
    out = dict(commit=git("rev-parse", "HEAD").decode().strip(), commits=len(commits), file_versions_read=len(blobs), distinct_paths=len({n for h in blobs for n in paths[h]}), compared_with_real_ids=bool(known),
               private_words_searched=len(words), rules=[*RULES, *known, "table with a row-level column", "file that must not be published"], unreadable=unread, problems=problems, ok=not problems and not unread)
    a.output.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"{out['commits']} commits, {out['file_versions_read']} file versions, {out['distinct_paths']} paths; compared with real ids: {'yes' if known else 'no'}")
    for (f, r), n in Counter((x["file"], x["rule"]) for x in problems).items():
        print(f"PROBLEM {f}: {r} ({n} version(s))")
    print("UNREADABLE " + "; ".join(unread) if unread else "", end="\n" if unread else "")
    print("clean" if out["ok"] else "NOT CLEAN")
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
