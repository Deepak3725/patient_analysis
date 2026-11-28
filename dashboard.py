"""Bokeh chart builders and insight text for the Patient Health dashboard.

Charts are built server-side for a given (factor, measure/kind, theme) and returned
as Bokeh `json_item` payloads, which the page embeds with BokehJS.
"""
from __future__ import annotations

from functools import lru_cache

import numpy as np
import pandas as pd
from bokeh.core.properties import value
from bokeh.embed import json_item
from bokeh.models import (BasicTicker, ColorBar, ColumnDataSource, FactorRange, HoverTool,
                          InlineStyleSheet, Label, LabelSet, Legend, LegendItem,
                          LinearColorMapper, NumeralTickFormatter, PrintfTickFormatter, Span,
                          Whisker)
from bokeh.plotting import figure

import data_processing as dp

FONT = "'DM Sans', 'Segoe UI', system-ui, -apple-system, sans-serif"
HEAD_FONT = "'Manrope', 'DM Sans', 'Segoe UI', system-ui, sans-serif"

THEMES = {
    "light": {
        "panel": "#FCFAF6", "grid": "#ECE6DC", "axis": "#B9B1A4", "text": "#24302B",
        "muted": "#6A736D", "accent": "#2F6F62", "accent_2": "#5E9488", "warm": "#B7834F",
        "no": "#8C9DAA", "yes": "#B46F4C", "unknown": "#CFC7BA", "tip_bg": "#FFFDF9",
        "tip_border": "#E2DACD", "seq": ["#F6F1E8", "#2B6457"], "neg": "#B46F4C", "mid": "#F6F1E8",
    },
    "dark": {
        "panel": "#2F3336", "grid": "#3E4447", "axis": "#5A6165", "text": "#ECEBE7",
        "muted": "#AAB0B3", "accent": "#74B9A8", "accent_2": "#93CBBD", "warm": "#D9AC72",
        "no": "#98ADBE", "yes": "#D6936B", "unknown": "#5A6165", "tip_bg": "#373C3F",
        "tip_border": "#4A5054", "seq": ["#3A4043", "#74B9A8"], "neg": "#D6936B", "mid": "#3B4144",
    },
}

STATUS_LABELS = ["No disease", "Disease"]


# ---------------------------------------------------------------- helpers
def _hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _blend(c1, c2, t):
    a, b = _hex_to_rgb(c1), _hex_to_rgb(c2)
    return "#%02x%02x%02x" % tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _luminance(h):
    r, g, b = (v / 255 for v in _hex_to_rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _seq_palette(T, n=9):
    return [_blend(T["seq"][0], T["seq"][1], i / (n - 1)) for i in range(n)]


def _div_palette(T, n=11):
    half = n // 2
    left = [_blend(T["neg"], T["mid"], i / half) for i in range(half)]
    right = [_blend(T["mid"], T["accent"], i / half) for i in range(half + 1)]
    return left + right


def _color_for(value, lo, hi, palette):
    t = 0 if hi == lo else (min(max(value, lo), hi) - lo) / (hi - lo)
    return palette[min(int(round(t * (len(palette) - 1))), len(palette) - 1)]


def _ink_on(bg, T):
    return "#FFFFFF" if _luminance(bg) < 0.45 else "#1E2824"


def _tooltip_css(T):
    return InlineStyleSheet(css=f"""
      .bk-Tooltip, :host {{
        --tooltip-color: {T['tip_bg']};
        --tooltip-text: {T['text']};
        --tooltip-border: {T['tip_border']};
      }}
      .bk-Tooltip {{ border-radius: 10px; box-shadow: 0 8px 24px rgba(0,0,0,.18); font-family: {FONT}; }}
    """)


def _tip(rows):
    """Small HTML tooltip: rows = [(label, field_template), ...]."""
    body = "".join(
        f'<div style="display:flex;justify-content:space-between;gap:14px;line-height:1.55">'
        f'<span style="opacity:.72">{k}</span><span style="font-weight:600">{v}</span></div>'
        for k, v in rows)
    return f'<div style="font-family:{FONT};font-size:12.5px;padding:4px 6px;min-width:150px">{body}</div>'


def _base(T, title, x_range=None, y_range=None, height=440, **kw):
    compact = T.get("compact", False)
    if compact:
        title = title.split(" · ")[0]
        height = min(height, 380) if height > 380 else height
    kw.setdefault("min_border_left", 40 if compact else 56)
    kw.setdefault("min_border_bottom", 48)
    p = figure(title=title, x_range=x_range, y_range=y_range, height=height,
               sizing_mode="stretch_width", tools="save,reset", toolbar_location="above",
               background_fill_color=T["panel"], border_fill_color=T["panel"],
               outline_line_color=None, output_backend=kw.pop("output_backend", "svg"), **kw)
    p.toolbar.autohide = True
    p.toolbar.logo = None
    p.stylesheets = [_tooltip_css(T)]
    p.title.text_font = HEAD_FONT
    p.title.text_font_size = "13px" if compact else "15px"
    p.title.text_font_style = "bold"
    p.title.text_color = T["text"]
    p.title.offset = 4
    for ax in (p.xaxis, p.yaxis):
        ax.axis_label_text_font = FONT
        ax.axis_label_text_font_size = "12.5px"
        ax.axis_label_text_font_style = "normal"
        ax.axis_label_text_color = T["muted"]
        ax.major_label_text_font = FONT
        ax.major_label_text_font_size = "12px"
        ax.major_label_text_color = T["muted"]
        ax.axis_line_color = T["axis"]
        ax.major_tick_line_color = T["axis"]
        ax.minor_tick_line_color = None
    p.xgrid.grid_line_color = None
    p.ygrid.grid_line_color = T["grid"]
    p.ygrid.grid_line_dash = [2, 4]
    return p


def _style_legend(p, T, location="top_left", orientation="horizontal"):
    for lg in p.legend:
        lg.location = location
        lg.orientation = orientation
        lg.background_fill_color = T["panel"]
        lg.background_fill_alpha = 0.85
        lg.border_line_color = None
        lg.label_text_font = FONT
        lg.label_text_font_size = "12px"
        lg.label_text_color = T["muted"]
        lg.glyph_height = 12
        lg.glyph_width = 12
        lg.spacing = 14
        lg.padding = 6


def _label(T, size="12px", color=None, bold=False, glyph=False, **kw):
    # LabelSet / text glyphs take a data spec (wrap in value()); single Label takes a plain string
    return dict(text_font=value(FONT) if glyph else FONT, text_font_size=size, text_color=color or T["text"],
                text_font_style="bold" if bold else "normal", **kw)


def _fmt_int(n):
    return f"{int(n):,}"


# ---------------------------------------------------------------- main charts
def categorical_rate_chart(df, col, T):
    s = dp.categorical_summary(df, col)
    ov = dp.overall(df)
    label = dp.factor_label(col)
    g = s["groups"]
    if not g:
        return None
    src = ColumnDataSource(dict(
        group=[x["group"] for x in g],
        rate=[x["rate"] for x in g],
        n=[_fmt_int(x["n"]) for x in g],
        k=[_fmt_int(x["disease"]) for x in g],
        rate_txt=[f"{x['rate']:.1f}%" for x in g],
        n_txt=[f"n = {_fmt_int(x['n'])}" for x in g],
        color=[T["accent"] if x["tested"] else T["unknown"] for x in g],
        hatch=["" if x["tested"] else "/" for x in g],
        note=["Included in test" if x["tested"] else "Not included in chi-square test" for x in g],
    ))
    p = _base(T, f"Disease rate by {dp.lc(label)}", x_range=[x["group"] for x in g], y_range=(0, 100))
    p.vbar(x="group", top="rate", width=0.6, source=src, fill_color="color", line_color=None,
           hatch_pattern="hatch", hatch_color=T["muted"], hatch_alpha=0.35, hatch_scale=8,
           border_radius=6, hover_fill_color=T["warm"], hover_line_color=None)
    p.add_layout(LabelSet(x="group", y="rate", text="rate_txt", source=src, y_offset=20,
                          text_align="center", **_label(T, "13px", bold=True, glyph=True)))
    p.add_layout(LabelSet(x="group", y="rate", text="n_txt", source=src, y_offset=6,
                          text_align="center", **_label(T, "11px", T["muted"], glyph=True)))
    p.add_layout(Span(location=ov["rate"], dimension="width", line_color=T["warm"],
                      line_dash=[6, 4], line_width=1.8))
    ref = p.line([g[0]["group"]] * 2, [float("nan")] * 2, line_color=T["warm"], line_dash=[6, 4],
                 line_width=1.8)
    p.add_layout(Legend(items=[LegendItem(label=f"Overall rate {ov['rate']:.1f}%", renderers=[ref])]),
                 "above")
    _style_legend(p, T, location="top_right")
    p.yaxis.axis_label = "Records with disease (%)"
    p.xaxis.axis_label = label
    p.yaxis.formatter = NumeralTickFormatter(format="0")
    p.add_tools(HoverTool(tooltips=_tip([(label, "@group"), ("Disease rate", "@rate_txt"),
                                         ("With disease", "@k of @n"), ("Status", "@note")])))
    return p


def categorical_count_chart(df, col, T):
    s = dp.categorical_summary(df, col)
    label = dp.factor_label(col)
    g = s["groups"]
    if not g:
        return None
    total = [x["n"] for x in g]
    src = ColumnDataSource(dict(
        group=[x["group"] for x in g],
        **{"No disease": [x["no_disease"] for x in g], "Disease": [x["disease"] for x in g]},
        total=total, total_txt=[_fmt_int(t) for t in total],
        nd_txt=[_fmt_int(x["no_disease"]) for x in g], d_txt=[_fmt_int(x["disease"]) for x in g],
        share=[f"{x['n'] / sum(total) * 100:.1f}%" for x in g],
    ))
    p = _base(T, f"Record count by {dp.lc(label)}", x_range=[x["group"] for x in g],
              y_range=(0, max(total) * 1.16))
    rs = p.vbar_stack(STATUS_LABELS, x="group", width=0.6, source=src,
                      color=[T["no"], T["yes"]], line_color=T["panel"], line_width=1.5,
                      hover_fill_alpha=0.75)
    p.add_layout(LabelSet(x="group", y="total", text="total_txt", source=src, y_offset=6,
                          text_align="center", **_label(T, "12.5px", bold=True, glyph=True)))
    legend = Legend(items=[LegendItem(label="No disease", renderers=[rs[0]]),
                           LegendItem(label="Disease", renderers=[rs[1]])])
    p.add_layout(legend, "above")
    _style_legend(p, T, location="top_left")
    p.yaxis.axis_label = "Records"
    p.xaxis.axis_label = label
    p.yaxis.formatter = NumeralTickFormatter(format="0,0")
    p.add_tools(HoverTool(renderers=list(rs), tooltips=_tip([
        (label, "@group"), ("Records", "@total_txt (@share of labelled)"),
        ("No disease", "@nd_txt"), ("Disease", "@d_txt")])))
    return p


def numeric_mean_chart(df, col, T):
    s = dp.numeric_summary(df, col)
    meta = dp.NUMERIC[col]
    if s["n"] == 0:
        return None
    g = s["groups"]
    src = ColumnDataSource(dict(
        status=STATUS_LABELS, mean=[x["mean"] for x in g],
        lower=[x["mean"] - x["ci"] for x in g], upper=[x["mean"] + x["ci"] for x in g],
        color=[T["no"], T["yes"]], n_txt=[f"n = {_fmt_int(x['n'])}" for x in g],
        mean_txt=[f"{x['mean']:.1f} {meta['unit']}" for x in g],
        median=[f"{x['median']:.1f}" for x in g], sd=[f"{x['sd']:.1f}" for x in g],
        ci_txt=[f"± {x['ci']:.2f}" for x in g],
    ))
    top = max(x["mean"] + x["ci"] for x in g)
    p = _base(T, f"Mean {dp.lc(meta['label'])} by disease status", x_range=STATUS_LABELS,
              y_range=(0, top * 1.22))
    p.vbar(x="status", top="mean", width=0.5, source=src, fill_color="color", line_color=None,
           border_radius=6, hover_fill_alpha=0.75)
    p.add_layout(Whisker(source=src, base="status", upper="upper", lower="lower",
                         line_color=T["text"], line_width=1.4,
                         upper_head=None, lower_head=None))
    p.add_layout(LabelSet(x="status", y="upper", text="mean_txt", source=src, y_offset=22,
                          text_align="center", **_label(T, "13px", bold=True, glyph=True)))
    p.add_layout(LabelSet(x="status", y="upper", text="n_txt", source=src, y_offset=7,
                          text_align="center", **_label(T, "11px", T["muted"], glyph=True)))
    p.yaxis.axis_label = f"Mean {dp.lc(meta['label'])} ({meta['unit']})"
    p.xaxis.axis_label = "Disease status · bars = mean, whiskers = 95% CI"
    p.add_tools(HoverTool(tooltips=_tip([("Status", "@status"), ("Mean", "@mean_txt"),
                                         ("95% CI", "@ci_txt"), ("Median", "@median"),
                                         ("Std. dev.", "@sd"), ("Readings", "@n_txt")])))
    return p


def numeric_box_chart(df, col, T):
    s = dp.numeric_summary(df, col)
    meta = dp.NUMERIC[col]
    if s["n"] == 0:
        return None
    g = s["groups"]
    src = ColumnDataSource(dict(
        status=STATUS_LABELS, q1=[x["q1"] for x in g], q3=[x["q3"] for x in g],
        med=[x["median"] for x in g], lo=[x["lo"] for x in g], hi=[x["hi"] for x in g],
        mean=[x["mean"] for x in g], color=[T["no"], T["yes"]],
        n_txt=[f"n = {_fmt_int(x['n'])}" for x in g],
        stat_txt=[f"{x['q1']:.1f} – {x['q3']:.1f}" for x in g],
        med_txt=[f"{x['median']:.1f} {meta['unit']}" for x in g],
        mean_txt=[f"{x['mean']:.1f} {meta['unit']}" for x in g],
        range_txt=[f"{x['min']:.0f} – {x['max']:.0f}" for x in g],
    ))
    lo = min(x["lo"] for x in g)
    hi = max(x["hi"] for x in g)
    pad = (hi - lo) * 0.14
    p = _base(T, f"{meta['label']} distribution by disease status", x_range=STATUS_LABELS,
              y_range=(lo - pad * 0.5, hi + pad))
    p.add_layout(Whisker(source=src, base="status", upper="hi", lower="lo", line_color=T["muted"],
                         line_width=1.3, upper_head=None, lower_head=None))
    p.segment(x0="status", x1="status", y0="lo", y1="hi", source=src, line_color=T["muted"])
    box = p.vbar(x="status", bottom="q1", top="q3", width=0.42, source=src, fill_color="color",
                 fill_alpha=0.88, line_color=T["panel"], line_width=1.5, border_radius=4,
                 hover_fill_alpha=1.0, hover_line_color=T["text"])
    p.rect(x="status", y="med", width=0.42, height=0.0001, source=src, line_color=T["panel"],
           line_width=2.5)
    p.scatter(x="status", y="mean", source=src, marker="diamond", size=13,
              fill_color=T["panel"], line_color=T["text"], line_width=1.4, legend_label="Mean")
    p.add_layout(LabelSet(x="status", y="hi", text="n_txt", source=src, y_offset=8,
                          text_align="center", **_label(T, "11.5px", T["muted"], glyph=True)))
    p.yaxis.axis_label = f"{meta['label']} ({meta['unit']})"
    p.xaxis.axis_label = "Disease status"
    _style_legend(p, T, location="top_right")
    p.add_tools(HoverTool(renderers=[box], tooltips=_tip([
        ("Status", "@status"), ("Median", "@med_txt"), ("Mean", "@mean_txt"),
        ("Middle 50%", "@stat_txt"), ("Full range", "@range_txt"), ("Readings", "@n_txt")])))
    return p


# ---------------------------------------------------------------- relationship charts
def categorical_heatmap(df, col, T):
    s = dp.categorical_summary(df, col)
    label = dp.factor_label(col)
    g = s["groups"]
    if not g:
        return None
    pal = _seq_palette(T)
    rows = dict(group=[], status=[], pct=[], color=[], ink=[], txt=[], cnt=[], n=[])
    for x in g:
        for status, k in [("No disease", x["no_disease"]), ("Disease", x["disease"])]:
            pct = k / x["n"] * 100 if x["n"] else 0
            c = _color_for(pct, 0, 100, pal)
            rows["group"].append(x["group"])
            rows["status"].append(status)
            rows["pct"].append(pct)
            rows["color"].append(c)
            rows["ink"].append(_ink_on(c, T))
            rows["txt"].append(f"{pct:.1f}%\n{_fmt_int(k)}" if T.get("compact")
                               else f"{pct:.1f}%  ·  {_fmt_int(k)}")
            rows["cnt"].append(_fmt_int(k))
            rows["n"].append(_fmt_int(x["n"]))
    src = ColumnDataSource(rows)
    groups = [x["group"] for x in g][::-1]
    p = _base(T, f"{label} × disease status · heatmap of row percentages", x_range=STATUS_LABELS,
              y_range=FactorRange(*groups), height=max(300, 74 * len(groups) + 120))
    p.rect(x="status", y="group", width=0.97, height=0.94, source=src, fill_color="color",
           line_color=T["panel"], line_width=3, border_radius=8)
    p.text(x="status", y="group", text="txt", source=src, text_align="center",
           text_baseline="middle", text_color="ink", text_font=value(FONT),
           text_font_size="11.5px" if T.get("compact") else "13px", text_font_style="bold",
           text_line_height=1.25)
    mapper = LinearColorMapper(palette=pal, low=0, high=100)
    cb = ColorBar(color_mapper=mapper, ticker=BasicTicker(desired_num_ticks=5),
                  formatter=PrintfTickFormatter(format="%d%%"), width=12,
                  background_fill_color=T["panel"], major_label_text_color=T["muted"],
                  major_label_text_font=FONT, title="% of group", title_text_color=T["muted"],
                  title_text_font=FONT, title_text_font_style="normal", bar_line_color=None,
                  major_tick_line_color=None)
    if T.get("compact"):
        cb.orientation, cb.width, cb.height = "horizontal", "auto", 10
        cb.title = "% of group"
        p.add_layout(cb, "below")
    else:
        p.add_layout(cb, "right")
    p.ygrid.grid_line_color = None
    p.xaxis.axis_label = "Disease status · % of group · count"
    p.yaxis.axis_label = label
    p.add_tools(HoverTool(tooltips=_tip([(label, "@group"), ("Status", "@status"),
                                         ("Share of group", "@pct{0.1}%"),
                                         ("Records", "@cnt of @n")])))
    return p


def correlation_heatmap(df, col, T):
    cols, corr, counts = dp.correlation_matrix(df)
    names = [dp.NUMERIC[c]["label"] if c in dp.NUMERIC else "Has disease" for c in cols]
    short = {"Systolic blood pressure": "Systolic BP", "Diastolic blood pressure": "Diastolic BP"}
    names = [short.get(n, n) for n in names]
    pal = _div_palette(T)
    cap = 0.25
    data = dict(x=[], y=[], r=[], color=[], ink=[], txt=[], n=[], hl=[])
    sel = cols.index(col) if col in cols else None
    for i, ci in enumerate(cols):
        for j, cj in enumerate(cols):
            r = corr[i, j]
            diag = i == j
            c = T["grid"] if diag or np.isnan(r) else _color_for(r, -cap, cap, pal)
            data["x"].append(names[j])
            data["y"].append(names[i])
            data["r"].append(float(r) if not np.isnan(r) else 0.0)
            data["color"].append(c)
            data["ink"].append(T["muted"] if diag else _ink_on(c, T))
            data["txt"].append("—" if diag else ("n/a" if np.isnan(r) else f"{r:+.2f}"))
            data["n"].append(_fmt_int(counts[i, j]))
            data["hl"].append(sel is not None and (i == sel or j == sel))
    src = ColumnDataSource(data)
    p = _base(T, f"Correlation matrix · {dp.factor_label(col)} highlighted, available pairs only",
              x_range=names, y_range=names[::-1], height=520)
    p.rect(x="x", y="y", width=0.96, height=0.94, source=src, fill_color="color",
           line_color=T["panel"], line_width=2, border_radius=6)
    hl_src = ColumnDataSource({k: [v for v, h in zip(data[k], data["hl"]) if h] for k in data})
    p.rect(x="x", y="y", width=0.96, height=0.94, source=hl_src, fill_alpha=0,
           line_color=T["warm"], line_width=2.4, border_radius=6)
    p.text(x="x", y="y", text="txt", source=src, text_align="center", text_baseline="middle",
           text_color="ink", text_font=value(FONT),
           text_font_size="9.5px" if T.get("compact") else "12.5px", text_font_style="bold")
    mapper = LinearColorMapper(palette=pal, low=-cap, high=cap)
    corr_cb = ColorBar(color_mapper=mapper, width=12, background_fill_color=T["panel"],
                          major_label_text_color=T["muted"], major_label_text_font=FONT,
                          title="Pearson r (scale capped at ±0.25)", title_text_color=T["muted"],
                          title_text_font=FONT, title_text_font_style="normal", bar_line_color=None,
                          major_tick_line_color=None)
    if T.get("compact"):
        corr_cb.orientation, corr_cb.width, corr_cb.height = "horizontal", "auto", 10
        p.add_layout(corr_cb, "below")
    else:
        p.add_layout(corr_cb, "right")
    p.xaxis.major_label_orientation = 0.9 if T.get("compact") else 0.6
    p.ygrid.grid_line_color = None
    p.add_tools(HoverTool(tooltips=_tip([("Row", "@y"), ("Column", "@x"), ("r", "@r{+0.000}"),
                                         ("Paired readings", "@n")])))
    return p


def _jitter(n, seed=7, amount=0.13):
    rng = np.random.default_rng(seed)
    return rng.uniform(-amount, amount, n)


def numeric_scatter(df, col, T, regression=False):
    meta = dp.NUMERIC[col]
    pair = df[[col, "Has_Disease"]].dropna()
    if pair.empty:
        return None
    x = pair[col].to_numpy(float)
    y = pair["Has_Disease"].to_numpy(int)
    yj = y + _jitter(len(y))
    status = np.where(y == 1, "Disease", "No disease")
    src = ColumnDataSource(dict(x=x, y=yj, status=status,
                                color=np.where(y == 1, T["yes"], T["no"])))
    title = (f"{meta['label']} vs disease status · descriptive regression fit" if regression
             else f"{meta['label']} vs disease status · scatter with vertical jitter")
    pad = (x.max() - x.min()) * 0.04
    p = _base(T, title, y_range=(-0.3, 1.3), x_range=(x.min() - pad, x.max() + pad), height=460,
              output_backend="canvas")
    p.xgrid.grid_line_color = T["grid"]
    p.xgrid.grid_line_dash = [2, 4]
    pts = p.scatter(x="x", y="y", source=src, size=5.5 if not regression else 4.5,
                    fill_color="color", line_color=None,
                    fill_alpha=0.42 if not regression else 0.22)
    p.add_tools(HoverTool(renderers=[pts], tooltips=_tip([
        (meta["label"], f"@x{{0.0}} {meta['unit']}"), ("Status", "@status")])))
    p.yaxis.ticker = [0, 1]
    p.yaxis.major_label_overrides = {0: "No disease (0)", 1: "Disease (1)"}
    p.xaxis.axis_label = f"{meta['label']} ({meta['unit']})"
    p.yaxis.axis_label = "Disease status"

    items = []
    if not regression:
        for status_val, name, colr in [(0, "No disease", T["no"]), (1, "Disease", T["yes"])]:
            m = x[y == status_val].mean()
            seg = p.segment(x0=m, x1=m, y0=status_val - 0.22, y1=status_val + 0.22,
                            line_color=T["text"], line_width=2.5)
            p.add_layout(Label(x=m, y=status_val + 0.24, text=f"mean {m:.1f}", text_align="center",
                               **_label(T, "11.5px", bold=True)))
            if status_val == 0:
                items.append(LegendItem(label="Group mean", renderers=[seg]))
        dummy_no = p.scatter([np.nan], [np.nan], fill_color=T["no"], line_color=None, size=9)
        dummy_yes = p.scatter([np.nan], [np.nan], fill_color=T["yes"], line_color=None, size=9)
        items = [LegendItem(label="No disease", renderers=[dummy_no]),
                 LegendItem(label="Disease", renderers=[dummy_yes])] + items
    else:
        # binned observed share (deciles) + logistic curve + linear (regplot-style) line
        bins = pd.qcut(pair[col], q=min(10, pair[col].nunique()), duplicates="drop")
        b = pair.groupby(bins, observed=True).agg(xm=(col, "mean"), rate=("Has_Disease", "mean"),
                                                  n=("Has_Disease", "size")).reset_index(drop=True)
        bsrc = ColumnDataSource(dict(x=b["xm"], y=b["rate"], n=b["n"],
                                     size=6 + 10 * np.sqrt(b["n"] / b["n"].max()),
                                     rate_txt=[f"{v * 100:.1f}%" for v in b["rate"]]))
        grid = np.linspace(x.min(), x.max(), 200)
        fit = dp.logistic_fit(x, y.astype(float))
        if fit:
            b0, b1 = fit
            curve = p.line(grid, 1 / (1 + np.exp(-(b0 + b1 * grid))), line_color=T["accent"],
                           line_width=3)
            items.append(LegendItem(label="Fitted logistic curve", renderers=[curve]))
        slope, intercept = np.polyfit(x, y, 1)
        lin = p.line(grid, intercept + slope * grid, line_color=T["warm"], line_width=2,
                     line_dash=[6, 4])
        items.append(LegendItem(label="Least-squares line", renderers=[lin]))
        bins_r = p.scatter(x="x", y="y", size="size", source=bsrc, fill_color=T["panel"],
                           line_color=T["text"], line_width=1.8)
        items.append(LegendItem(label="Observed share in decile bin", renderers=[bins_r]))
        p.add_tools(HoverTool(renderers=[bins_r], tooltips=_tip([
            (f"Bin mean {meta['label']}", f"@x{{0.0}} {meta['unit']}"),
            ("Share with disease", "@rate_txt"), ("Readings in bin", "@n")])))
        p.yaxis.axis_label = "Disease status / share with disease"
        p.yaxis.ticker = [0, 0.25, 0.5, 0.75, 1]
        p.yaxis.major_label_overrides = {0: "0 · No disease", 0.25: "25%", 0.5: "50%",
                                         0.75: "75%", 1: "1 · Disease"}
        p.ygrid.ticker = [0, 0.25, 0.5, 0.75, 1]
    legend = Legend(items=items)
    p.add_layout(legend, "above")
    _style_legend(p, T)
    return p


def association_chart(df, T):
    rows = dp.association_overview(df)
    if not rows:
        return None
    rows = rows[::-1]
    src = ColumnDataSource(dict(
        label=[r["label"] for r in rows], effect=[r["effect"] for r in rows],
        color=[T["accent"] if r["type"] == "categorical" else T["warm"] for r in rows],
        metric=[r["metric"] for r in rows], p=[r["p_text"] for r in rows],
        n=[_fmt_int(r["n"]) for r in rows],
        kind=["Categorical (Cramér's V)" if r["type"] == "categorical" else "Numeric (|r|)" for r in rows],
        txt=[f"{r['effect']:.3f}" if T.get("compact") else f"{r['effect']:.3f}  ·  p {r['p_text']}"
             for r in rows],
    ))
    short = {"Systolic blood pressure": "Systolic BP", "Diastolic blood pressure": "Diastolic BP",
             "Cholesterol level": "Cholesterol", "Diabetes status": "Diabetes"}
    if T.get("compact"):
        src.data["label"] = [short.get(l, l) for l in src.data["label"]]
    p = _base(T, "Association strength · all factors",
              y_range=list(src.data["label"]),
              x_range=(0, max(r["effect"] for r in rows) * (1.3 if T.get("compact") else 1.45)),
              height=420, min_border_left=10)
    p.hbar(y="label", right="effect", height=0.62, source=src, fill_color="color",
           line_color=None, border_radius=5, hover_fill_alpha=0.75)
    p.add_layout(LabelSet(x="effect", y="label", text="txt", source=src, x_offset=8,
                          text_baseline="middle", **_label(T, "11.5px", T["muted"], glyph=True)))
    p.add_layout(Span(location=0.1, dimension="height", line_color=T["muted"], line_dash=[4, 4],
                      line_width=1.2))
    p.add_layout(Label(x=0.1, y=0, y_units="screen", x_offset=5, y_offset=4,
                       text="0.1" if T.get("compact") else "0.1 ≈ start of a small effect", **_label(T, "11px", T["muted"])))
    d1 = p.hbar(y=[rows[0]["label"]], right=[0], height=0, fill_color=T["accent"], line_color=None)
    d2 = p.hbar(y=[rows[0]["label"]], right=[0], height=0, fill_color=T["warm"], line_color=None)
    p.add_layout(Legend(items=[LegendItem(label="Categorical · Cramér's V", renderers=[d1]),
                               LegendItem(label="Numeric · |point-biserial r|", renderers=[d2])]),
                 "above")
    _style_legend(p, T)
    p.ygrid.grid_line_color = None
    p.xgrid.grid_line_color = T["grid"]
    p.xgrid.grid_line_dash = [2, 4]
    p.xaxis.axis_label = "Effect size (0 = no association)"
    p.add_tools(HoverTool(tooltips=_tip([("Factor", "@label"), ("Type", "@kind"),
                                         ("Effect size", "@effect{0.000}"), ("p-value", "@p"),
                                         ("Records used", "@n")])))
    return p


MAIN_BUILDERS = {
    ("categorical", "rate"): categorical_rate_chart,
    ("categorical", "count"): categorical_count_chart,
    ("numeric", "mean"): numeric_mean_chart,
    ("numeric", "box"): numeric_box_chart,
}


def relationship_figure(df, col, kind, T):
    ftype = dp.factor_type(col)
    if kind == "heatmap":
        return categorical_heatmap(df, col, T) if ftype == "categorical" else correlation_heatmap(df, col, T)
    if ftype != "numeric":
        return None
    return numeric_scatter(df, col, T, regression=(kind == "regression"))


# ---------------------------------------------------------------- insight text
def _strength_sentence(effect, metric):
    return {
        "negligible": f"The effect size ({metric}) is negligible",
        "small": f"The effect size ({metric}) is small",
        "moderate": f"The effect size ({metric}) is moderate",
        "large": f"The effect size ({metric}) is large",
    }[effect]


def categorical_insight(df, col):
    s = dp.categorical_summary(df, col)
    t = s["test"]
    label = dp.factor_label(col)
    tested = [g for g in s["groups"] if g["tested"]]
    ov = dp.overall(df)
    out = {"type": "categorical", "label": label, "groups": s["groups"], "test": t,
           "overall_rate": ov["rate"], "gap": s["gap"], "sensitivity": None}
    if not t.get("ok") or not tested:
        out["text"] = "Not enough labelled records in two or more groups to run a test."
        return out
    hi = max(tested, key=lambda g: g["rate"])
    lo = min(tested, key=lambda g: g["rate"])
    sig = t["p"] < 0.05
    parts = [
        f"In this dataset the disease rate was highest in the “{hi['group']}” group "
        f"({hi['rate']:.1f}%, n = {hi['n']:,}) and lowest in “{lo['group']}” "
        f"({lo['rate']:.1f}%, n = {lo['n']:,}), a gap of {s['gap']:.1f} percentage points.",
        (f"The chi-square test suggests {dp.lc(label)} and disease status are associated "
         f"(p {t['p_text'] if t['p_text'].startswith('<') else '= ' + t['p_text']}). "
         if sig else
         f"The chi-square test found no clear association (p = {t['p_text']}). "),
        f"{_strength_sentence(t['effect'], 'Cramér’s V = ' + format(t['v'], '.3f'))}"
        + (", so a small p-value here reflects the large sample more than a strong link." if sig and t['effect'] in ("negligible", "small") else "."),
    ]
    if t["excluded_unknown"]:
        parts.append(f"{t['excluded_unknown']:,} “Unknown” records are shown in the chart but excluded from the test.")
    out["text"] = " ".join(parts)
    if col == "Cholesterol_Level":
        nomap = df[~df["Cholesterol_Mapped"]]
        ss = dp.categorical_summary(df, col, subset=nomap)
        out["sensitivity"] = {
            "groups": [g for g in ss["groups"] if g["tested"]], "test": ss["test"],
            "mapped": int(df["Cholesterol_Mapped"].sum()),
        }
    return out


def numeric_insight(df, col):
    s = dp.numeric_summary(df, col)
    meta = dp.NUMERIC[col]
    out = {"type": "numeric", "label": meta["label"], "unit": meta["unit"], "summary": s}
    if not s.get("ok"):
        out["text"] = "Not enough real readings in both disease groups to compare."
        return out
    a, b = s["groups"]
    higher = "higher" if s["diff"] > 0 else "lower"
    sig = s["r_p"] < 0.05
    out["text"] = (
        f"Records with disease had a {higher} mean {dp.lc(meta['label'])} "
        f"({b['mean']:.1f} vs {a['mean']:.1f} {meta['unit']}, difference {s['diff']:+.1f}). "
        + (f"The point-biserial correlation is r = {s['r']:+.3f} (p {s['r_p_text'] if s['r_p_text'].startswith('<') else '= ' + s['r_p_text']}), "
           f"a {s['effect']} association in this dataset. " if sig else
           f"The correlation is r = {s['r']:+.3f} (p = {s['r_p_text']}), with no clear association. ")
        + f"Only {s['n']:,} of {len(df):,} labelled records ({s['n'] / len(df) * 100:.0f}%) have a real reading; "
          f"placeholders and impossible values were excluded, not filled."
    )
    return out


def _serialize(fig, compact):
    """json_item for a figure; on phones the card header already names the chart, so the
    in-chart title is dropped and long x-axis captions lose their parenthetical notes."""
    if fig is None:
        return None
    if compact:
        fig.title.text = ""
        for ax in fig.xaxis:
            if ax.axis_label and " (" in ax.axis_label and "kg" not in ax.axis_label                     and "mmHg" not in ax.axis_label and "bpm" not in ax.axis_label                     and "years" not in ax.axis_label:
                ax.axis_label = ax.axis_label.split(" (")[0]
    return json_item(fig)


class Dashboard:
    """Holds the cleaned data once and caches chart payloads per (factor, view, theme)."""

    def __init__(self, result: dp.CleanResult):
        self.result = result
        self.df = result.df

    @lru_cache(maxsize=256)
    def main_chart(self, col, measure, theme, compact=False):
        T = dict(THEMES[theme], compact=compact)
        builder = MAIN_BUILDERS.get((dp.factor_type(col), measure))
        if builder is None:
            raise ValueError("This measure is not available for the selected factor.")
        fig = builder(self.df, col, T)
        return _serialize(fig, compact)

    @lru_cache(maxsize=256)
    def relationship_chart(self, col, kind, theme, compact=False):
        fig = relationship_figure(self.df, col, kind, dict(THEMES[theme], compact=compact))
        return _serialize(fig, compact)

    @lru_cache(maxsize=8)
    def association_chart(self, theme, compact=False):
        fig = association_chart(self.df, dict(THEMES[theme], compact=compact))
        return _serialize(fig, compact)

    def insight(self, col):
        return categorical_insight(self.df, col) if dp.factor_type(col) == "categorical" \
            else numeric_insight(self.df, col)
