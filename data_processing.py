"""Data loading, cleaning and statistics for the Patient Health dashboard.

Reproduces the cleaning notebook (`cleaning (9).ipynb`) in reusable code so the
dashboard does not depend on a pre-exported `final_dataset.csv`.

No identifying fields (Patient_ID, Name, Notes, Diagnosis_Code, Medications,
visit dates) are kept in the analysis frame that the dashboard uses.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

BASE_DIR = Path(__file__).resolve().parent

# Candidate locations for the raw file (first one that exists wins).
# The provided file is named .xls but is plain CSV text, so it is read with read_csv.
DATA_CANDIDATES = [
    os.environ.get("PATIENT_DATA_PATH", ""),
    BASE_DIR / "Data_Analytics_" / "patient_health_record.xls",
    BASE_DIR / "Data_Analytics_" / "patient_health_record.csv",
    BASE_DIR / "Data_Analytics_" / "Patient_Health_Records_Raw (1).csv",
    BASE_DIR / "data" / "patient_health_record.csv",
    BASE_DIR / "patient_health_record.csv",
]

MISSING_TOKENS = ["", "N/A", "n/a", "unknown", "Unknown", "None"]

MAPPINGS = {
    "Gender": {"M": "Male", "male": "Male", "F": "Female", "FEMALE": "Female"},
    "City": {"NY": "New York", "newyork": "New York", "Nwe Yrok": "New York",
             "la": "Los Angeles", "chicago": "Chicago"},
    "Heart_Rate": {"eighty": "80"},
    "Diabetic": {"y": "Yes", "Yes": "Yes", "N": "No", "no": "No"},
    "Smoker": {"yes": "Yes", "No": "No", "Former": "Former", "EX-smoker": "Former"},
    "BMI": {"22kg/m2": "22"},
    "Blood_Pressure": {"120 over 80": "120/80", "120 - 80": "120/80"},
    # Assumption carried over from the notebook: 190 mg/dL -> Normal (<200), 250 mg/dL -> High (240+)
    "Cholesterol_Level": {"190": "Normal", "250": "High", "normal": "Normal", "high": "High"},
}

# Plausibility ranges used by the cleaning notebook
VALID_RANGES = {
    "Age": (0, 120),
    "BMI": (10, 60),
    "Heart_Rate": (30, 210),
    "Systolic_BP": (60, 250),
    "Diastolic_BP": (30, 150),
}

AGE_ORDER = ["Under 18", "Adult (18-39)", "Middle age (40-64)", "Senior (65+)"]

# ---------------------------------------------------------------- factor metadata
CATEGORICAL = {
    "Smoker": {"label": "Smoking status", "order": ["No", "Former", "Yes"]},
    "Diabetic": {"label": "Diabetes status", "order": ["No", "Yes"]},
    "Cholesterol_Level": {"label": "Cholesterol level", "order": ["Normal", "High"]},
    "Age_Group": {"label": "Age group", "order": AGE_ORDER},
    "Gender": {"label": "Gender", "order": ["Female", "Male"]},
    "City": {"label": "City", "order": ["Boston", "Chicago", "Los Angeles", "New York"]},
}
NUMERIC = {
    "BMI": {"label": "BMI", "unit": "kg/m²"},
    "Age": {"label": "Age", "unit": "years"},
    "Systolic_BP": {"label": "Systolic blood pressure", "unit": "mmHg"},
    "Diastolic_BP": {"label": "Diastolic blood pressure", "unit": "mmHg"},
    "Heart_Rate": {"label": "Heart rate", "unit": "bpm"},
}
FACTOR_ORDER = list(CATEGORICAL) + list(NUMERIC)

MEASURES = {
    "categorical": [("rate", "Disease rate (%)"), ("count", "Patient count")],
    "numeric": [("mean", "Mean by disease status"), ("box", "Distribution (box plot)")],
}
RELATIONSHIP_KINDS = {
    "categorical": {"heatmap": True, "scatter": False, "regression": False},
    "numeric": {"heatmap": True, "scatter": True, "regression": True},
}


def factor_type(col: str) -> str:
    if col in CATEGORICAL:
        return "categorical"
    if col in NUMERIC:
        return "numeric"
    raise KeyError(col)


def factor_label(col: str) -> str:
    return (CATEGORICAL.get(col) or NUMERIC.get(col))["label"]


def lc(label: str) -> str:
    """Lower-case a label for use mid-sentence, keeping acronyms such as BMI."""
    return " ".join(w if w.isupper() else w.lower() for w in label.split(" "))


class DataUnavailable(RuntimeError):
    """Raised when the raw data cannot be found or does not look right."""


# ---------------------------------------------------------------- cleaning
@dataclass
class CleanResult:
    df: pd.DataFrame
    raw_rows: int
    dropped_unlabelled: int
    quality: list = field(default_factory=list)
    source: str = ""


REQUIRED_COLUMNS = {"Age", "Gender", "City", "BMI", "Blood_Pressure", "Heart_Rate",
                    "Cholesterol_Level", "Diabetic", "Smoker", "Has_Disease"}


def find_data_file() -> Path:
    for cand in DATA_CANDIDATES:
        if cand and Path(cand).is_file():
            return Path(cand)
    raise DataUnavailable(
        "The raw patient file was not found. Place 'patient_health_record.xls' (CSV text) "
        "in the 'Data_Analytics_' folder, or set the PATIENT_DATA_PATH environment variable."
    )


def load_and_clean(path: Path | None = None) -> CleanResult:
    path = path or find_data_file()
    try:
        raw = pd.read_csv(path, dtype=str, encoding="utf-8")
    except Exception as exc:  # unreadable / wrong format
        raise DataUnavailable(f"Could not read '{path.name}' as CSV text: {exc}") from exc

    missing_cols = REQUIRED_COLUMNS - set(raw.columns)
    if missing_cols:
        raise DataUnavailable(f"The data file is missing required columns: {sorted(missing_cols)}")

    df = raw.copy()
    raw_rows = len(df)

    # 1. Trim + collapse whitespace, unify missing tokens
    for c in df.columns:
        df[c] = df[c].str.strip().str.replace(r"\s+", " ", regex=True)
    df = df.replace(MISSING_TOKENS, np.nan)

    # 2. Placeholder flags (thousands of identical default entries are not genuine readings)
    flag_age = df["Age"].eq("twenty")
    flag_hr = df["Heart_Rate"].eq("eighty")
    flag_bmi = df["BMI"].isin(["22kg/m2", "22.5"])
    flag_bp = df["Blood_Pressure"].isin(["120 over 80", "120 - 80", "120/80"])
    flag_chol = df["Cholesterol_Level"].isin(["190", "250"])

    # 3. Standardise labels
    for col, mapping in MAPPINGS.items():
        df[col] = df[col].replace(mapping)

    # 4. Split blood pressure and convert to numbers
    bp = df["Blood_Pressure"].str.extract(r"(\d+)/(\d+)")
    df["Systolic_BP"], df["Diastolic_BP"] = bp[0], bp[1]
    num_cols = list(NUMERIC)
    parsed = {c: pd.to_numeric(df[c], errors="coerce") for c in num_cols}
    non_numeric_text = {c: int((df[c].notna() & parsed[c].isna()).sum()) for c in num_cols}
    for c in num_cols:
        df[c] = parsed[c].astype(float)

    # 5. Impossible values -> NaN
    impossible = {}
    for c, (lo, hi) in VALID_RANGES.items():
        bad = (df[c] < lo) | (df[c] > hi)
        impossible[c] = bad
        df.loc[bad, c] = np.nan

    # 6. Placeholders -> NaN (never filled with medians)
    placeholder = {"Age": flag_age, "BMI": flag_bmi, "Heart_Rate": flag_hr,
                   "Systolic_BP": flag_bp, "Diastolic_BP": flag_bp}
    for c, flag in placeholder.items():
        df.loc[flag, c] = np.nan

    # 7. Outcome: drop rows without a disease label
    labelled = df["Has_Disease"].isin(["0", "1"])
    dropped = int((~labelled).sum())
    keep = labelled.values
    df = df.loc[keep].copy()
    df["Has_Disease"] = df["Has_Disease"].astype(int)

    # 8. Derived / filled categorical fields
    df["Age_Group"] = pd.cut(df["Age"], bins=[-1, 17, 39, 64, 120], labels=AGE_ORDER).astype(object)
    for c in ["Age_Group", "Gender", "City", "Diabetic", "Smoker", "Cholesterol_Level"]:
        df[c] = df[c].fillna("Unknown").astype(str)
    df["Cholesterol_Mapped"] = flag_chol[keep].values

    # Data-quality summary computed on labelled rows
    n = len(df)
    quality = []
    for c in num_cols:
        valid = int(df[c].notna().sum())
        ph = placeholder[c][keep]
        imp = impossible[c][keep]
        quality.append({
            "field": c,
            "label": NUMERIC[c]["label"],
            "unit": NUMERIC[c]["unit"],
            "valid": valid,
            "missing": n - valid,
            "coverage": round(valid / n * 100, 1) if n else 0.0,
            "placeholder": int(ph.sum()),
            "impossible": int(imp.sum()),
        })

    # Keep only analysis fields — no names, IDs, notes, diagnosis codes, medications or dates
    keep_cols = ["Has_Disease"] + list(CATEGORICAL) + list(NUMERIC) + ["Cholesterol_Mapped"]
    df = df[keep_cols].reset_index(drop=True)
    return CleanResult(df=df, raw_rows=raw_rows, dropped_unlabelled=dropped,
                       quality=quality, source=path.name)


# ---------------------------------------------------------------- statistics
def effect_label_v(v: float) -> str:
    if v < 0.1:
        return "negligible"
    if v < 0.3:
        return "small"
    if v < 0.5:
        return "moderate"
    return "large"


def effect_label_r(r: float) -> str:
    a = abs(r)
    if a < 0.1:
        return "negligible"
    if a < 0.3:
        return "small"
    if a < 0.5:
        return "moderate"
    return "large"


def fmt_p(p: float) -> str:
    if p is None or np.isnan(p):
        return "n/a"
    return "< 0.001" if p < 0.001 else f"{p:.3f}"


def overall(df: pd.DataFrame) -> dict:
    n = len(df)
    k = int(df["Has_Disease"].sum())
    return {"n": n, "disease": k, "rate": k / n * 100 if n else float("nan")}


def group_order(col: str, values) -> list:
    base = [g for g in CATEGORICAL[col]["order"] if g in set(values)]
    extra = sorted(v for v in set(values) if v not in base and v != "Unknown")
    tail = ["Unknown"] if "Unknown" in set(values) else []
    return base + extra + tail


def chi_square(df: pd.DataFrame, col: str) -> dict:
    """Chi-square test of independence (scipy default, Yates correction for 2x2), Unknown excluded."""
    known = df[df[col] != "Unknown"]
    table = pd.crosstab(known[col], known["Has_Disease"])
    if table.shape[0] < 2 or table.shape[1] < 2:
        return {"ok": False, "n": int(table.values.sum())}
    chi2, p, dof, _ = stats.chi2_contingency(table)
    n = int(table.values.sum())
    v = float(np.sqrt(chi2 / (n * (min(table.shape) - 1))))
    return {"ok": True, "chi2": float(chi2), "dof": int(dof), "p": float(p),
            "p_text": fmt_p(p), "v": v, "effect": effect_label_v(v), "n": n,
            "excluded_unknown": int((df[col] == "Unknown").sum())}


def categorical_summary(df: pd.DataFrame, col: str, subset: pd.DataFrame | None = None) -> dict:
    data = df if subset is None else subset
    g = data.groupby(col)["Has_Disease"].agg(["count", "sum"])
    groups = []
    for name in group_order(col, g.index):
        n, k = int(g.loc[name, "count"]), int(g.loc[name, "sum"])
        groups.append({"group": name, "n": n, "disease": k, "no_disease": n - k,
                       "rate": k / n * 100 if n else float("nan"),
                       "tested": name != "Unknown"})
    test = chi_square(data, col)
    known = [x for x in groups if x["tested"]]
    gap = (max(x["rate"] for x in known) - min(x["rate"] for x in known)) if len(known) > 1 else float("nan")
    return {"groups": groups, "test": test, "gap": gap}


def numeric_summary(df: pd.DataFrame, col: str) -> dict:
    pair = df[[col, "Has_Disease"]].dropna()
    groups = []
    for status, name in [(0, "No disease"), (1, "Disease")]:
        s = pair.loc[pair["Has_Disease"] == status, col]
        if len(s):
            q1, med, q3 = s.quantile([0.25, 0.5, 0.75])
            iqr = q3 - q1
            lo_w = s[s >= q1 - 1.5 * iqr].min()
            hi_w = s[s <= q3 + 1.5 * iqr].max()
            se = s.std(ddof=1) / np.sqrt(len(s)) if len(s) > 1 else float("nan")
        else:
            q1 = med = q3 = lo_w = hi_w = se = float("nan")
        groups.append({"group": name, "status": status, "n": int(len(s)),
                       "mean": float(s.mean()) if len(s) else float("nan"),
                       "median": float(med), "sd": float(s.std(ddof=1)) if len(s) > 1 else float("nan"),
                       "q1": float(q1), "q3": float(q3), "lo": float(lo_w), "hi": float(hi_w),
                       "min": float(s.min()) if len(s) else float("nan"),
                       "max": float(s.max()) if len(s) else float("nan"),
                       "ci": 1.96 * se})
    result = {"groups": groups, "n": int(len(pair)), "missing": int(len(df) - len(pair))}
    a = pair.loc[pair["Has_Disease"] == 0, col]
    b = pair.loc[pair["Has_Disease"] == 1, col]
    if len(a) > 2 and len(b) > 2:
        t, tp = stats.ttest_ind(a, b, equal_var=False)
        r, rp = stats.pointbiserialr(pair["Has_Disease"], pair[col])
        result.update({"ok": True, "t": float(t), "t_p": float(tp), "t_p_text": fmt_p(tp),
                       "diff": float(b.mean() - a.mean()), "r": float(r), "r_p": float(rp),
                       "r_p_text": fmt_p(rp), "effect": effect_label_r(r)})
    else:
        result["ok"] = False
    return result


def correlation_matrix(df: pd.DataFrame) -> tuple[list, np.ndarray, np.ndarray]:
    """Pairwise Pearson correlations (available pairs only) + pairwise sample sizes."""
    cols = list(NUMERIC) + ["Has_Disease"]
    sub = df[cols].astype(float)
    corr = sub.corr().values
    mask = sub.notna().astype(int)
    counts = (mask.T @ mask).values
    return cols, corr, counts


def logistic_fit(x: np.ndarray, y: np.ndarray, iters: int = 50):
    """Plain IRLS logistic regression (descriptive curve only). Returns (b0, b1) or None."""
    if len(x) < 10 or np.std(x) == 0:
        return None
    mu_x, sd_x = x.mean(), x.std()
    z = (x - mu_x) / sd_x
    X = np.column_stack([np.ones_like(z), z])
    beta = np.zeros(2)
    for _ in range(iters):
        eta = X @ beta
        p = 1 / (1 + np.exp(-eta))
        w = np.clip(p * (1 - p), 1e-9, None)
        grad = X.T @ (y - p)
        hess = X.T @ (X * w[:, None])
        step = np.linalg.solve(hess, grad)
        beta += step
        if np.max(np.abs(step)) < 1e-10:
            break
    b1 = beta[1] / sd_x
    b0 = beta[0] - beta[1] * mu_x / sd_x
    return float(b0), float(b1)


def association_overview(df: pd.DataFrame) -> list:
    rows = []
    for col in CATEGORICAL:
        t = chi_square(df, col)
        if t.get("ok"):
            rows.append({"factor": col, "label": factor_label(col), "type": "categorical",
                         "effect": t["v"], "metric": "Cramér's V", "p": t["p"],
                         "p_text": t["p_text"], "n": t["n"]})
    for col in NUMERIC:
        s = numeric_summary(df, col)
        if s.get("ok"):
            rows.append({"factor": col, "label": factor_label(col), "type": "numeric",
                         "effect": abs(s["r"]), "signed": s["r"], "metric": "|r|", "p": s["r_p"],
                         "p_text": s["r_p_text"], "n": s["n"]})
    return sorted(rows, key=lambda r: r["effect"], reverse=True)


if __name__ == "__main__":  # quick verification printout
    res = load_and_clean()
    d = res.df
    print("source:", res.source, "raw rows:", res.raw_rows, "dropped:", res.dropped_unlabelled)
    print("labelled:", overall(d))
    for c in CATEGORICAL:
        s = categorical_summary(d, c)
        t = s["test"]
        print(c, [(g["group"], g["n"], round(g["rate"], 1)) for g in s["groups"]],
              f"chi2={t['chi2']:.2f} df={t['dof']} p={t['p_text']} V={t['v']:.3f} n={t['n']}")
    for c in NUMERIC:
        s = numeric_summary(d, c)
        print(c, [(g["group"], g["n"], round(g["mean"], 2)) for g in s["groups"]],
              f"r={s['r']:.3f} p={s['r_p_text']} t={s['t']:.2f} n={s['n']}")
    nomap = d[~d["Cholesterol_Mapped"]]
    s = categorical_summary(d, "Cholesterol_Level", subset=nomap)
    print("chol unmapped", [(g["group"], g["n"], round(g["rate"], 1)) for g in s["groups"]], s["test"]["v"])
    for q in res.quality:
        print(q)
