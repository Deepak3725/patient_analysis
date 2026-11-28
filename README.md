# Patient Health & Disease Status — interactive dashboard

An educational, browser-based dashboard (Flask + Bokeh + HTML/CSS/JS) that explores how
demographic, lifestyle and clinical factors are **associated with** `Has_Disease` in the
project dataset. It describes associations only: it does not claim causes, predict anyone's
health, or give medical advice.

## Project layout

```
Dashboard/
├── app.py               Flask routes (page + JSON API); loads & cleans data once at start-up
├── data_processing.py   Cleaning pipeline (reproduces the cleaning notebook) + statistics
├── dashboard.py         Bokeh chart builders, light/dark chart themes, insight text
├── templates/
│   ├── index.html       Page layout
│   ├── _insight.html    Group values / test results panel
│   └── _relationship.html  Relationship-plot summary panel
├── static/
│   ├── style.css        Light/dark theme, responsive layout
│   └── app.js           Filters, theme toggle, relationship plots, chart embedding
├── requirements.txt     Pinned dependencies (incl. gunicorn for production)
├── gunicorn.conf.py     Production server settings (auto-loaded by `gunicorn app:app`)
├── render.yaml          Render Blueprint (build/start commands, health check)
├── .python-version      Python version used on Render (3.12.8)
└── Data_Analytics_/
    ├── patient_health_record.xls   Raw data (CSV text despite the .xls name)
    ├── cleaning (9) (1).ipynb
    └── Analysis_data (2) (1).ipynb
```

## Run it locally

Windows (PowerShell), from this folder:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Then open **http://127.0.0.1:5000** in a browser. Stop the server with `Ctrl+C`.

The raw file is looked up in `Data_Analytics_/` (`patient_health_record.xls`, `.csv`, or
`Patient_Health_Records_Raw (1).csv`). To use another location, set
`PATIENT_DATA_PATH` before starting, e.g. `$env:PATIENT_DATA_PATH="C:\path\file.csv"`.
If the file is missing or unreadable, the page shows an explanatory message instead of failing.

## Deploy on Render

| Setting | Value |
|---|---|
| Runtime | Python 3 (version pinned to 3.12.8 by `.python-version`) |
| Build command | `pip install -r requirements.txt` |
| Start command | `gunicorn app:app` |
| Health check path | `/healthz` |

`gunicorn app:app` automatically reads `gunicorn.conf.py`, which binds to `0.0.0.0:$PORT`
(Render sets `PORT`), uses 1 worker × 4 threads, and preloads the dataset once. Override with the
`WEB_CONCURRENCY`, `GUNICORN_THREADS` or `GUNICORN_TIMEOUT` environment variables if needed.
`/healthz` returns `200 {"status": "ok"}` when the dataset is loaded and `503` otherwise.
`render.yaml` lets you create the service as a Render Blueprint; an existing service created in the
dashboard can keep using the same build/start commands above.

## How updates work

* The CSV is read and cleaned **once** when the server starts (`data_processing.load_and_clean`).
* Changing a control makes the browser call a Flask JSON route:
  * `GET /api/view?factor=…&measure=…&theme=…` → main chart, KPI values, insight panel
  * `GET /api/relationship?factor=…&kind=heatmap|scatter|regression&theme=…`
  * `GET /api/overview?theme=…` → association-strength chart
* Each response carries a Bokeh `json_item`, embedded with `Bokeh.embed.embed_item`.
  Hover tooltips are Bokeh `HoverTool`s. Chart payloads are cached per factor/view/theme.
* BokehJS is served from the installed Bokeh package (`/vendor/bokeh/bokeh.min.js`), so the
  dashboard works **offline**. Web fonts (DM Sans, Manrope) load from Google Fonts when online
  and fall back to system fonts otherwise.
* Light/Dark mode re-themes the page via CSS variables and re-requests the charts in the
  matching palette. The choice is remembered in the browser. Narrow screens (< 640 px) receive
  compact chart layouts.

## Cleaning rules (mirrors the cleaning notebook)

* Trim whitespace; treat `""`, `N/A`, `n/a`, `unknown`, `Unknown`, `None` as missing.
* Standardise labels (gender, city spellings, diabetic y/N, smoker EX-smoker → Former, …).
* **Placeholders are not real readings** → set to missing: Age `twenty`, BMI `22kg/m2` and
  `22.5`, blood pressure `120/80` / `120 over 80` / `120 - 80`, heart rate `eighty`.
* **Impossible values** → missing: age outside 0–120, BMI outside 10–60, heart rate outside
  30–210, systolic outside 60–250, diastolic outside 30–150.
* Numeric gaps are **not** filled (no medians). Each comparison uses its own available records.
* Rows without a `Has_Disease` label are dropped (10,000 → 8,241).
* **Cholesterol mapping assumption**: `190` → Normal, `250` → High. The insight panel repeats the
  test without those rows as a sensitivity check.
* Missing categories become `Unknown`; they are shown in counts but excluded from chi-square tests.
* Names, IDs, notes, diagnosis codes, medications and dates are dropped; no patient-level
  records are displayed.

Run `python data_processing.py` to print the verification statistics.

## License

Released under the MIT License. See [LICENSE](LICENSE).
