"""Flask entry point for the Patient Health & Disease Status dashboard.

Run:  python app.py   (then open http://127.0.0.1:5000)

Update flow: the browser calls the JSON routes below whenever a control changes; each route
returns a Bokeh `json_item` (embedded with BokehJS) plus server-rendered insight HTML.
The CSV is read and cleaned once at start-up.
"""
from __future__ import annotations

import math

import bokeh
from bokeh.util.paths import bokehjs_path
from flask import Flask, jsonify, render_template, request, send_from_directory

import dashboard as dash
import data_processing as dp

app = Flask(__name__)
# Bokeh json_item payloads are order-sensitive (models are defined at first use), so keep key order.
app.json.sort_keys = False

LOAD_ERROR = None
DASH = None
try:
    DASH = dash.Dashboard(dp.load_and_clean())
except dp.DataUnavailable as exc:
    LOAD_ERROR = str(exc)
except Exception as exc:  # unexpected data problem: show it on the page, not as a stack trace
    LOAD_ERROR = f"The data could not be prepared: {exc}"


@app.template_filter("pct")
def _pct(v, digits=1):
    return "—" if v is None or (isinstance(v, float) and math.isnan(v)) else f"{v:.{digits}f}%"


app.add_template_filter(dp.lc, "lc")


@app.template_filter("num")
def _num(v, digits=1):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return "—"
    return f"{v:,.{digits}f}" if digits else f"{int(round(v)):,}"


def _factors():
    return [{"value": c, "label": dp.factor_label(c), "type": dp.factor_type(c)}
            for c in dp.FACTOR_ORDER]


def _measures():
    return {k: [{"value": v, "label": l} for v, l in items] for k, items in dp.MEASURES.items()}


def _theme():
    t = request.args.get("theme", "light")
    return t if t in dash.THEMES else "light"


def _compact():
    return request.args.get("compact") == "1"


def _factor():
    col = request.args.get("factor", "Smoker")
    if col not in dp.FACTOR_ORDER:
        raise ValueError(f"Unknown factor '{col}'.")
    return col


@app.errorhandler(ValueError)
def _bad_request(exc):
    return jsonify(error=str(exc)), 400


@app.errorhandler(500)
def _server_error(exc):
    msg = "Something went wrong while building this view. Please try another selection."
    if request.path.startswith("/api/"):
        return jsonify(error=msg), 500
    return render_template("index.html", error=msg, factors=_factors(), measures=_measures(),
                           bokeh_version=bokeh.__version__), 500


@app.route("/")
def index():
    ctx = {"error": LOAD_ERROR, "factors": _factors(), "measures": _measures(),
           "bokeh_version": bokeh.__version__}
    if DASH is not None:
        r = DASH.result
        ctx.update(overall=dp.overall(DASH.df), quality=r.quality, raw_rows=r.raw_rows,
                   dropped=r.dropped_unlabelled, source=r.source,
                   chol_mapped=int(DASH.df["Cholesterol_Mapped"].sum()))
    return render_template("index.html", **ctx)


@app.route("/vendor/bokeh/<path:filename>")
def bokeh_js(filename):
    """Serve BokehJS from the installed package so the page works offline."""
    return send_from_directory(bokehjs_path() / "js", filename, max_age=86400)


def _require_data():
    if DASH is None:
        return jsonify(error=LOAD_ERROR or "Data is not available."), 503
    return None


@app.route("/api/view")
def api_view():
    if (resp := _require_data()) is not None:
        return resp
    col, theme = _factor(), _theme()
    ftype = dp.factor_type(col)
    valid = [m for m, _ in dp.MEASURES[ftype]]
    measure = request.args.get("measure")
    if measure not in valid:
        measure = valid[0]
    chart = DASH.main_chart(col, measure, theme, _compact())
    ins = DASH.insight(col)
    ov = dp.overall(DASH.df)

    if ftype == "categorical":
        t = ins["test"]
        metrics = {
            "factor_value": f"V = {t['v']:.3f}" if t.get("ok") else "—",
            "factor_caption": f"Cramér’s V · {t['effect']}" if t.get("ok") else "Test unavailable",
            "used": f"{t['n']:,}",
            "used_caption": f"{t['n'] / ov['n'] * 100:.0f}% of labelled records",
            "used_pct": round(t["n"] / ov["n"] * 100, 1),
        }
    else:
        s = ins["summary"]
        metrics = {
            "factor_value": f"r = {s['r']:+.3f}" if s.get("ok") else "—",
            "factor_caption": (f"point-biserial r · {s['effect']}" if s.get("ok")
                               else "Correlation unavailable"),
            "used": f"{s['n']:,}",
            "used_caption": f"{s['n'] / ov['n'] * 100:.0f}% have a real reading",
            "used_pct": round(s["n"] / ov["n"] * 100, 1),
        }

    return jsonify(
        factor=col, factor_label=ins["label"], type=ftype, measure=measure,
        chart=chart, empty=chart is None,
        metrics=metrics,
        insight_html=render_template("_insight.html", ins=ins, overall=ov),
    )


@app.route("/api/relationship")
def api_relationship():
    if (resp := _require_data()) is not None:
        return resp
    col, theme = _factor(), _theme()
    ftype = dp.factor_type(col)
    kinds = dp.RELATIONSHIP_KINDS[ftype]
    kind = request.args.get("kind", "heatmap")
    if kind not in kinds:
        raise ValueError(f"Unknown plot type '{kind}'.")
    if not kinds[kind]:
        return jsonify(factor=col, kind=kind, chart=None, kinds=kinds, unavailable=True,
                       message=(f"{kind.capitalize()} plots need a numeric reading on the x-axis. "
                                f"{dp.factor_label(col)} is categorical, so use the heatmap instead."))
    chart = DASH.relationship_chart(col, kind, theme, _compact())
    ins = DASH.insight(col)
    return jsonify(factor=col, kind=kind, kinds=kinds, chart=chart, empty=chart is None,
                   summary_html=render_template("_relationship.html", ins=ins, kind=kind,
                                                label=dp.factor_label(col)))


@app.route("/api/overview")
def api_overview():
    if (resp := _require_data()) is not None:
        return resp
    return jsonify(chart=DASH.association_chart(_theme(), _compact()))


@app.route("/healthz")
def healthz():
    """Health check for the hosting platform: 200 when the dataset is loaded, 503 otherwise."""
    if DASH is None:
        return jsonify(status="error", detail=LOAD_ERROR or "Data is not available."), 503
    return jsonify(status="ok", records=len(DASH.df))


if __name__ == "__main__":
    # Local development only. In production the app is served by Gunicorn (see gunicorn.conf.py).
    import os
    app.run(debug=False, host="127.0.0.1", port=int(os.environ.get("PORT", "5000")))
