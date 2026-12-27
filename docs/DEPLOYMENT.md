# Running and hosting the dashboard

[Open the live dashboard](https://sachinu25-zippto-night-owl-dashboardapp-4hqs5x.streamlit.app/) on Streamlit Community Cloud. Visitors can explore the aggregate results and download the report and CFO memo without signing in.

The [public repository](https://github.com/sachinu25/zippto-night-owl) contains the dashboard and aggregate data. See [GitHub Actions](https://github.com/sachinu25/zippto-night-owl/actions) for workflow results and the [README](../README.md) for dashboard access.

## Local setup

Use Python 3.11 from the repository root. Create a virtual environment with `python -m venv .venv`. In PowerShell activate it with `.\.venv\Scripts\Activate.ps1`, or use `source .venv/bin/activate` on macOS or Linux.

```bash
python -m pip install -r requirements.txt
python -m pip check
python -m streamlit run dashboard/app.py --server.address 127.0.0.1
```

Use the URL in the console. Verify that the CFO Control Tower loads, both PDF downloads are available, and Ask the Data responds offline. Stop the server with Ctrl+C.

The app reads about 7 MB from `dashboard/data/`. No database, private data directory or API key is required. Windows uses PyArrow 22.0.0 because Application Control blocked the Parquet DLL in 26.0.1 on the test machine. Other platforms keep 26.0.1. Theme and headless defaults live in `.streamlit/config.toml`.

## Streamlit Community Cloud settings

1. Select `sachinu25/zippto-night-owl` and branch `main` in [Streamlit Community Cloud](https://share.streamlit.io).
2. Set the entry point to `dashboard/app.py` and choose Python 3.11. The root `requirements.txt` supplies the runtime.
3. Leave secrets empty. Use `ZIPPTO_FORCE_OFFLINE=1` to enforce offline answers if the host supplies other credentials. Never point a hosted instance at a private checkout.
4. Check the build log and open the app in a private browser window. Verify the dashboard, downloads and copilot. If the URL changes, update the README and [submission links](SUBMISSION.md).

The optional Anthropic integration can transmit prompts to a third party and incur charges. Keep any personal key in a private local environment only.

## Verification

Install `requirements-dev.txt` for the tests. Run `python scripts/verify_fresh_clone.py` from a committed checkout and `python scripts/release_audit.py` with full Git history. The clone check uses the active interpreter. Recreate the virtual environment to test a clean installation.

The Linux workflow in `.github/workflows/ci.yml` installs development dependencies, runs pytest, the synthetic demo, every dashboard page and the offline copilot, then scans Git history. Local package resolution does not verify the hosted runtime. See the [test report](../reports/TEST_REPORT.md).
