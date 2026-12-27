"""Counts quoted in the docs (pages, steps, checks, tests ...), read from the project itself so that they cannot go stale.

    python -m src.reporting.project_counts      # writes reports/project_counts.json
"""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys

import pandas as pd

from src.config import REPORTS_DIR, ROOT, TABLES_DIR


def _literal(path, name):
    for n in ast.walk(ast.parse((ROOT / path).read_text(encoding="utf-8"))):
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == name for t in n.targets):
            return n.value
    raise KeyError(name)


def _tests() -> dict[str, int]:
    r = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    files = re.findall(r"^tests[\\/](test_\w+\.py)::", r.stdout, re.M)
    if r.returncode or not files:
        raise RuntimeError("tests could not be collected:\n" + r.stdout[-800:] + r.stderr[-800:])
    return pd.Series(files).value_counts().sort_index().to_dict()


def build() -> dict:
    nav = ast.literal_eval(_literal("dashboard/app.py", "NAV"))
    ai = json.loads((REPORTS_DIR / "ai_eval_results.json").read_text(encoding="utf-8"))
    rec, ev, facts = (pd.read_csv(TABLES_DIR / f) for f in ("reconciliation.csv", "evidence_crosscheck.csv", "facts.csv"))
    val = json.loads((REPORTS_DIR / "data_quality" / "validation_report.json").read_text(encoding="utf-8"))
    dax = pd.read_json(ROOT / "powerbi" / "validation_results.json")
    tests = _tests()
    ok = lambda s: int(s.astype(str).str.upper().isin(["TRUE", "PASS", "MATCH", "OK"]).sum())  # noqa: E731
    return dict(pages=sum(len(v) for v in nav.values()), page_groups=len(nav), pipeline_steps=len(_literal("run_all.py", "STEPS").elts),
                sql_python_checks=len(rec), sql_python_matches=ok(rec["match"]),
                evidence_checks=len(ev), evidence_matches=ok(ev["match"]),
                validation_checks=val["checks"], validation_passed=val["passed"], dax_checks=len(dax), dax_pass=ok(dax.status),
                ai_questions=ai["n_cases"], ai_passed=ai["n_passed"], ai_attacks=ai["n_attacks"], ai_blocked=ai["n_attacks_blocked"], facts=len(facts), tables=len(list(TABLES_DIR.glob("*.csv"))),
                slides=int(re.findall(r"slide[s]? (?:\d+–)?(\d+)\*\*", (ROOT / "docs" / "PRESENTATION.md").read_text(encoding="utf-8"))[-1]),
                tests=sum(tests.values()), test_files=len(tests), tests_by_file=tests)


def run(verbose=True) -> dict:
    c = build()
    (REPORTS_DIR / "project_counts.json").write_text(json.dumps(c, indent=1), encoding="utf-8")
    if verbose:
        print(json.dumps(c, indent=1))
    return c


if __name__ == "__main__":
    run()
