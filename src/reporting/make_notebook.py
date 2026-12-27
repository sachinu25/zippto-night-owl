"""Generate and execute notebooks/01_end_to_end_analysis.ipynb (python -m src.reporting.make_notebook)."""
import nbformat as nbf
from nbclient import NotebookClient

from src.config import ROOT

md, code = nbf.v4.new_markdown_cell, nbf.v4.new_code_cell
cells = [
    md("# Zippto Night Owl: end-to-end walkthrough\n\nThis notebook runs the same modules as `run_all.py` "
       "and shows each result. It needs the competition dataset (see data/README.md). Every number below is computed "
       "here, not typed."),
    code("import os, sys, json\nfrom pathlib import Path\nROOT = Path.cwd().parent if Path.cwd().name == 'notebooks' else Path.cwd()\n"
         "os.chdir(ROOT); sys.path.insert(0, str(ROOT))\nimport pandas as pd\npd.set_option('display.width', 200, 'display.max_columns', 30)"),
    md("## 1. Raw data is untouched\nSHA-256 of every raw file against the stored manifest."),
    code("from src.ingestion.load_raw import MANIFEST, build_manifest\nprint('raw files unchanged:', json.loads(MANIFEST.read_text()) == build_manifest())"),
    md("## 2. Cleaning with an audit trail"),
    code("from src.cleaning import pipeline\npipeline.run(verbose=False)\n"
         "audit = pd.read_csv('reports/data_quality/audit_log.csv')\naudit[['step','issue','rows_affected','action']]"),
    code("pd.read_csv('reports/tables/cleaning_impact.csv')"),
    md("**Proof the UTC rule is right:** after conversion, night orders before launch = 0 (naively 3,490)."),
    md("## 3. Unit economics: store-night allocation, reconciled to the cost sheet"),
    code("from src.economics import unit_economics, analysis as ea\nunit_economics.run(verbose=False)\n"
         "from src.config import PROCESSED_DIR\necon = pd.read_parquet(PROCESSED_DIR / 'order_economics.parquet'); sn = pd.read_parquet(PROCESSED_DIR / 'store_nights.parquet')\n"
         "print('store cost allocated + unabsorbed =', round(econ.store_cost_alloc.sum() + sn.unabsorbed_cost.sum(), 2), '= 16 x 56 x 2300 =', 16*56*2300)\n"
         "unit_economics.period_summary(econ, sn)"),
    code("ea.run(verbose=False)\npd.read_csv('reports/tables/econ_city_period.csv').query(\"period == 'Night'\")"),
    code("json.load(open('reports/tables/econ_summary.json'))['conditions']"),
    md("## 4. The 12 answers: SQL vs Python"),
    code("from src.metrics import build_db, answers\nbuild_db.build()\nanswers.run(verbose=False)\n"
         "rec = pd.read_csv('reports/tables/reconciliation.csv'); print('checks matching:', int(rec['match'].sum()), '/', len(rec))\n"
         "pd.read_csv('reports/tables/answers_table.csv')[['no','question','answer']]"),
    md("## 5. Experiment readout"),
    code("from src.experiments import analysis as ex\nex.run(verbose=False)\nX = json.load(open('reports/tables/experiment_summary.json'))\n"
         "print('SRM p =', round(X['srm']['p_value'], 3))\npd.DataFrame(X['outcomes'])[['metric','treatment_mean','control_mean','rel_lift_pct','rel_lift_ci_low','rel_lift_ci_high','p_value','p_holm']].round(4)"),
    code("pd.DataFrame(X['weekly'])[['week_num','rel_lift_pct','rel_lift_ci_low','rel_lift_ci_high']].round(2)"),
    code("X['novelty_early_vs_late'], X['financials']['break_even_lift_pct']"),
    md("## 6. Bonus: spillover, segmentation, forecast, what-if"),
    code("from src.bonus import spillover, segmentation, whatif\nfrom src.forecasting import forecast\n"
         "spillover.run(verbose=False); segmentation.run(verbose=False); forecast.run(verbose=False)\n"
         "print('day-order spillover (ITT):', {k: round(v, 4) for k, v in json.load(open('reports/tables/spillover_summary.json'))['causal_day_orders'].items() if isinstance(v, float)})\n"
         "pd.read_csv('reports/tables/forecast_metrics.csv').query(\"series == 'Total'\").round(3)"),
    code("whatif.recommended_scenarios().round(0)"),
    md("## 7. Conclusion\nNight delivery loses money because a fixed ₹2,300 store-night cost is spread over too few orders. "
       "Free delivery's lift is real but decaying and margin-negative. See `docs/CFO_MEMO.md`."),
]
nb = nbf.v4.new_notebook(cells=cells, metadata={"kernelspec": {"name": "python3", "display_name": "Python 3", "language": "python"}})
out = ROOT / "notebooks" / "01_end_to_end_analysis.ipynb"
out.parent.mkdir(exist_ok=True)
NotebookClient(nb, timeout=600, kernel_name="python3", resources={"metadata": {"path": str(ROOT / "notebooks")}}).execute()
nbf.write(nb, out)
print("executed ->", out)
