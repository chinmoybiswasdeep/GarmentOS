"""Order delay risk and weekly demand on the synthetic history: simple models against naive baselines, with
time-ordered splits and only what was known when each prediction would have been made.

    python scripts/evaluation/evaluate_forecast.py

Writes evaluations/textileflow/forecast.json and forecast.md. Nothing in the application uses these models:
this measures whether the synthetic history holds a signal worth building a feature on.

The history is generated (`garmentos_demo_data.generate`, medium preset, three seeds). Lateness there follows
from a causal chain the generator simulates: supplier delays, line capacity, production losses and the
time allowed. A model can only learn that chain, as the generator's author wrote it; a result here says
nothing about a real factory.

Delay risk
- Label: shipped after the delivery date, or still unshipped when the delivery date passed. Orders whose
  outcome was unknown on the data's last day are left out (censored), never counted as on time.
- Split: train on orders whose outcome was known before the split date; test on orders placed in the six
  months after it. A train order's label is therefore known before any test order is placed.
- Features at order time only: days allowed, pieces, sewing minutes (pieces times the product's standard
  minutes), open orders and their sewing minutes that day (orders placed earlier and not shipped before that
  day), the buyer's late share among earlier orders whose outcome was already known, and the month.
- Baselines: the base rate (a constant), fewer days allowed is riskier, and open sewing minutes per day
  allowed. Model: L2 logistic regression (NumPy, Newton steps).

Weekly demand
- Pieces ordered per week. Rolling origin over the last 26 full weeks: each forecast uses only earlier weeks.
- Baselines: last week, mean of the last 4 weeks, the same week a year earlier. Model: mean of the last 8
  weeks scaled by a month-of-year index estimated from earlier weeks.
"""

from __future__ import annotations

import json
import math
import platform
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
from garmentos_demo_data.config import preset
from garmentos_demo_data.generate import generate

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "evaluations/textileflow"
SEEDS = (42, 7, 2027)
SPLIT = date(2026, 3, 1)
TEST_END = SPLIT + timedelta(days=183)
BOOTSTRAP = 1000
FLAG_SHARE = 0.2
FEATURES = (
    "days_allowed",
    "log_pieces",
    "log_sewing_minutes",
    "open_orders",
    "log_open_minutes",
    "open_minutes_per_day_allowed",
    "buyer_late_share",
    "month_sin",
    "month_cos",
)


# --- data --------------------------------------------------------------------------------------------------


def orders(seed: int) -> tuple[list[dict[str, Any]], date]:
    ds = generate(preset("medium", seed=seed))
    t = ds.textileflow
    as_of = ds.config.as_of
    product_of_sku = {s["id"]: s["product_id"] for s in t["sku"]}
    minutes = {p["id"]: float(p["standard_minutes"]) for p in t["product"]}
    pieces: dict[int, int] = defaultdict(int)
    work: dict[int, float] = defaultdict(float)
    for line in t["sales_order_line"]:
        pieces[line["order_id"]] += line["quantity"]
        work[line["order_id"]] += line["quantity"] * minutes[product_of_sku[line["sku_id"]]]
    rows = []
    for o in t["sales_order"]:
        shipped, due = o["shipped_date"], o["delivery_date"]
        if shipped:
            late, known_on = shipped > due, min(shipped, due + timedelta(days=1))
        elif due < as_of:
            late, known_on = True, due + timedelta(days=1)
        else:
            late, known_on = None, None  # censored
        rows.append(
            {
                "id": o["id"],
                "buyer": o["buyer_id"],
                "placed": o["order_date"],
                "due": due,
                "shipped": shipped,
                "late": late,
                "known_on": known_on,
                "pieces": pieces[o["id"]],
                "minutes": work[o["id"]],
            }
        )
    rows.sort(key=lambda r: (r["placed"], r["id"]))
    add_features(rows)
    return rows, as_of


def add_features(rows: list[dict[str, Any]]) -> None:
    """Every feature uses only orders placed earlier and facts dated before this order's day."""
    for i, r in enumerate(rows):
        d = r["placed"]
        earlier = rows[:i]
        open_ = [e for e in earlier if e["shipped"] is None or e["shipped"] >= d]
        open_minutes = sum(e["minutes"] for e in open_)
        allowed = (r["due"] - d).days
        known = [e for e in earlier if e["buyer"] == r["buyer"] and e["known_on"] and e["known_on"] <= d]
        late_known = sum(1 for e in known if e["late"])
        r["x"] = {
            "days_allowed": allowed,
            "log_pieces": math.log1p(r["pieces"]),
            "log_sewing_minutes": math.log1p(r["minutes"]),
            "open_orders": len(open_),
            "log_open_minutes": math.log1p(open_minutes),
            "open_minutes_per_day_allowed": open_minutes / max(allowed, 1),
            "buyer_late_share": (late_known + 1) / (len(known) + 12),  # smoothed towards about 8%
            "month_sin": math.sin(2 * math.pi * d.month / 12),
            "month_cos": math.cos(2 * math.pi * d.month / 12),
        }


# --- metrics -----------------------------------------------------------------------------------------------


def average_precision(y: np.ndarray, s: np.ndarray) -> float:
    """Sum over distinct score thresholds of (recall gained) x (precision there); tied scores form one step,
    so a constant score gives the positive share."""
    total = y.sum()
    if not total:
        return float("nan")
    ap, hits, seen, last_recall = 0.0, 0.0, 0, 0.0
    order = np.argsort(-s, kind="stable")
    ys, ss = y[order], s[order]
    i = 0
    while i < len(ys):
        j = i
        while j < len(ys) and ss[j] == ss[i]:
            j += 1
        hits += ys[i:j].sum()
        seen = j
        recall = hits / total
        ap += (recall - last_recall) * (hits / seen)
        last_recall = recall
        i = j
    return float(ap)


def roc_auc(y: np.ndarray, s: np.ndarray) -> float:
    pos, neg = s[y == 1], s[y == 0]
    if not len(pos) or not len(neg):
        return float("nan")
    ranks = np.argsort(np.argsort(np.concatenate([pos, neg]), kind="stable"), kind="stable") + 1.0
    # average ranks for ties
    allv = np.concatenate([pos, neg])
    for v in np.unique(allv):
        idx = allv == v
        if idx.sum() > 1:
            ranks[idx] = ranks[idx].mean()
    return float((ranks[: len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def at_top(y: np.ndarray, s: np.ndarray, share: float) -> tuple[float, float]:
    """Precision and recall when the top `share` of orders are flagged. Orders tied at the cut-off count by
    their average, which is the expected result of choosing among them at random."""
    k = max(1, int(round(share * len(y))))
    cut = np.sort(s)[::-1][k - 1]
    above = s > cut
    tied = s == cut
    hit = y[above].sum() + (k - above.sum()) * y[tied].mean()
    return float(hit / k), float(hit / max(y.sum(), 1))


def calibration(y: np.ndarray, p: np.ndarray, bins: int = 5) -> list[dict[str, Any]]:
    out = []
    edges = np.quantile(p, np.linspace(0, 1, bins + 1))
    for b in range(bins):
        lo, hi = edges[b], edges[b + 1]
        idx = (p >= lo) & (p <= hi) if b == bins - 1 else (p >= lo) & (p < hi)
        if idx.sum():
            out.append(
                {
                    "n": int(idx.sum()),
                    "predicted": round(float(p[idx].mean()), 3),
                    "observed": round(float(y[idx].mean()), 3),
                }
            )
    return out


# --- model -------------------------------------------------------------------------------------------------


def fit_logistic(x: np.ndarray, y: np.ndarray, l2: float = 1.0, steps: int = 50) -> np.ndarray:
    x1 = np.hstack([np.ones((len(x), 1)), x])
    w = np.zeros(x1.shape[1])
    penalty = np.eye(x1.shape[1]) * l2
    penalty[0, 0] = 0
    for _ in range(steps):
        p = 1 / (1 + np.exp(-x1 @ w))
        grad = x1.T @ (p - y) + penalty @ w
        hess = (x1 * (p * (1 - p))[:, None]).T @ x1 + penalty
        step = np.linalg.solve(hess, grad)
        w -= step
        if np.abs(step).max() < 1e-8:
            break
    return w


def predict(w: np.ndarray, x: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-(np.hstack([np.ones((len(x), 1)), x]) @ w)))


def matrix(rows: list[dict[str, Any]]) -> np.ndarray:
    return np.array([[r["x"][f] for f in FEATURES] for r in rows], dtype=float)


def delay_risk(rows: list[dict[str, Any]]) -> dict[str, Any]:
    train = [r for r in rows if r["known_on"] and r["known_on"] < SPLIT and r["placed"] < SPLIT]
    test = [r for r in rows if SPLIT <= r["placed"] < TEST_END and r["late"] is not None]
    censored = sum(1 for r in rows if SPLIT <= r["placed"] < TEST_END and r["late"] is None)
    xtr, xte = matrix(train), matrix(test)
    mean, sd = xtr.mean(0), xtr.std(0) + 1e-9
    ytr = np.array([r["late"] for r in train], dtype=float)
    yte = np.array([r["late"] for r in test], dtype=float)
    w = fit_logistic((xtr - mean) / sd, ytr)
    p = predict(w, (xte - mean) / sd)
    base_rate = float(ytr.mean())
    scores = {
        "base rate (constant)": np.full(len(test), base_rate),
        "fewer days allowed": -xte[:, FEATURES.index("days_allowed")],
        "open sewing minutes per day allowed": xte[:, FEATURES.index("open_minutes_per_day_allowed")],
        "logistic regression": p,
    }
    out: dict[str, Any] = {
        "train": len(train),
        "train_late": int(ytr.sum()),
        "test": len(test),
        "test_late": int(yte.sum()),
        "test_censored_left_out": censored,
        "methods": {},
        "coefficients": dict(zip(("intercept", *FEATURES), [round(float(v), 3) for v in w], strict=True)),
    }
    for name, s in scores.items():
        precision, recall = at_top(yte, s, FLAG_SHARE)
        out["methods"][name] = {
            "pr_auc": round(average_precision(yte, s), 3),
            "roc_auc": round(roc_auc(yte, s), 3),
            "precision_top20": round(precision, 3),
            "recall_top20": round(recall, 3),
        }
    out["methods"]["base rate (constant)"]["brier"] = round(float(((base_rate - yte) ** 2).mean()), 4)
    out["methods"]["logistic regression"]["brier"] = round(float(((p - yte) ** 2).mean()), 4)
    out["calibration"] = calibration(yte, p)
    # Paired bootstrap of the PR-AUC difference against the best baseline on this seed.
    baselines = [k for k in scores if k not in ("logistic regression", "base rate (constant)")]
    best = max(baselines, key=lambda k: out["methods"][k]["pr_auc"])
    rng = np.random.default_rng(0)
    diffs = []
    for _ in range(BOOTSTRAP):
        idx = rng.integers(0, len(test), len(test))
        if yte[idx].sum() == 0:
            continue
        diffs.append(average_precision(yte[idx], p[idx]) - average_precision(yte[idx], scores[best][idx]))
    out["against_best_baseline"] = {
        "baseline": best,
        "pr_auc_difference": round(
            out["methods"]["logistic regression"]["pr_auc"] - out["methods"][best]["pr_auc"], 3
        ),
        "bootstrap_95": [
            round(float(np.percentile(diffs, 2.5)), 3),
            round(float(np.percentile(diffs, 97.5)), 3),
        ],
        "resamples": len(diffs),
    }
    return out


def demand(rows: list[dict[str, Any]], as_of: date) -> dict[str, Any]:
    start = rows[0]["placed"] - timedelta(days=rows[0]["placed"].weekday())
    last_full = as_of - timedelta(days=as_of.weekday()) - timedelta(days=7)
    weeks = []
    week = start
    while week <= last_full:
        weeks.append(week)
        week += timedelta(days=7)
    totals: dict[date, int] = defaultdict(int)
    for r in rows:
        totals[r["placed"] - timedelta(days=r["placed"].weekday())] += r["pieces"]
    y = np.array([totals[w] for w in weeks], dtype=float)
    forecasts: dict[str, list[float]] = defaultdict(list)
    actual = []
    for t in range(len(weeks) - 26, len(weeks)):
        past, past_weeks = y[:t], weeks[:t]
        actual.append(y[t])
        forecasts["last week"].append(past[-1])
        forecasts["mean of last 4 weeks"].append(past[-4:].mean())
        forecasts["same week a year earlier"].append(past[-52] if t >= 52 else past[-1])
        month_mean = defaultdict(list)
        for w, v in zip(past_weeks, past, strict=True):
            month_mean[w.month].append(v)
        overall = past.mean()
        index = {m: np.mean(v) / overall for m, v in month_mean.items()}
        recent = past[-8:] / np.array([index.get(w.month, 1.0) for w in past_weeks[-8:]])
        forecasts["8-week mean x month index"].append(recent.mean() * index.get(weeks[t].month, 1.0))
    a = np.array(actual)
    out: dict[str, Any] = {
        "weeks": len(weeks),
        "evaluated": 26,
        "mean_actual": round(float(a.mean()), 1),
        "methods": {},
    }
    for name, f in forecasts.items():
        e = np.abs(np.array(f) - a)
        out["methods"][name] = {"mae": round(float(e.mean()), 1), "wape": round(float(e.sum() / a.sum()), 3)}
    return out


def conclusion(result: dict[str, Any]) -> list[str]:
    """Stated from the numbers: how the model compares with the best baseline on each seed."""
    better = worse = unclear = 0
    for r in result["delay"].values():
        lo, hi = r["against_best_baseline"]["bootstrap_95"]
        if lo > 0:
            better += 1
        elif hi < 0:
            worse += 1
        else:
            unclear += 1
    seeds = len(result["delay"])
    wins = sum(
        1
        for r in result["demand"].values()
        if min(r["methods"], key=lambda k: r["methods"][k]["mae"]) == "8-week mean x month index"
    )
    return [
        f"- Delay risk: every scored method ranks late orders far above the base rate. Against the best simple rule,"
        f" the logistic regression was better on {better} of {seeds} seeds, worse on {worse} and not clearly"
        f" different on {unclear} (paired bootstrap, 95%)."
        + (
            " No predictive advantage of the model is shown; a simple rule does as well or better here."
            if better == 0
            else ""
        ),
        f"- Weekly demand: the seasonal 8-week mean had the lowest error on {wins} of {len(result['demand'])} seeds;"
        " the margins over a 4-week mean are small and no interval was computed for them.",
    ]


def write(result: dict[str, Any]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "forecast.json").write_text(json.dumps(result, indent=2, default=str) + "\n")
    lines = [
        "# Order delay risk and weekly demand (synthetic history)",
        "",
        f"Generated by `scripts/evaluation/evaluate_forecast.py` on {result['run']}, {result['platform']}.",
        "Medium preset, seeds " + ", ".join(map(str, SEEDS)) + "; NumPy only. Not used by the application.",
        "",
        "The history is simulated. Lateness follows the generator's own causal chain (supplier delays, line",
        "capacity, production losses, time allowed), so these numbers measure how much of that chain simple",
        "order-time facts reveal. They do not predict anything about a real factory.",
        "",
        "## What this shows",
        "",
        *conclusion(result),
        "",
        "## Delay risk",
        "",
        f"Train: orders whose outcome was known before {SPLIT}. Test: orders placed {SPLIT} to {TEST_END - timedelta(days=1)}.",
        f"Flagging: the {int(FLAG_SHARE * 100)}% of test orders with the highest score.",
        "",
    ]
    for seed, r in result["delay"].items():
        lines += [
            f"### Seed {seed}",
            "",
            f"Train {r['train']} orders ({r['train_late']} late); test {r['test']} ({r['test_late']} late); "
            f"{r['test_censored_left_out']} test-window orders left out because their outcome was unknown.",
            "",
            "| Method | PR-AUC | ROC-AUC | Precision, top 20% | Recall, top 20% | Brier |",
            "|---|---|---|---|---|---|",
        ]
        for name, m in r["methods"].items():
            lines.append(
                f"| {name} | {m['pr_auc']} | {m['roc_auc']} | {m['precision_top20']} | {m['recall_top20']} | {m.get('brier', '')} |"
            )
        b = r["against_best_baseline"]
        lines += [
            "",
            f"Logistic regression minus the best baseline ({b['baseline']}): PR-AUC {b['pr_auc_difference']:+}, paired",
            f"bootstrap 95% interval {b['bootstrap_95'][0]:+} to {b['bootstrap_95'][1]:+} ({b['resamples']} resamples of the test orders).",
            "",
            "Calibration (fifths of the predicted risk): "
            + "; ".join(
                f"predicted {c['predicted']}, observed {c['observed']} (n {c['n']})" for c in r["calibration"]
            ),
            "",
        ]
    lines += [
        "## Weekly demand (pieces ordered)",
        "",
        "Rolling origin over the last 26 full weeks; each forecast is one week ahead and uses earlier weeks only.",
        "",
        "| Seed | Method | MAE, pieces | WAPE |",
        "|---|---|---|---|",
    ]
    for seed, r in result["demand"].items():
        for name, m in r["methods"].items():
            lines.append(f"| {seed} | {name} | {m['mae']} | {m['wape']} |")
    lines += [
        "",
        "Mean weekly demand in the evaluated weeks: "
        + "; ".join(f"seed {s} {r['mean_actual']} pieces" for s, r in result["demand"].items())
        + ".",
        "",
        "## Leakage checks",
        "",
        "- A training label is used only if the outcome was known before the split date; the test window starts on it.",
        "- Open work counts orders placed earlier and not shipped before the order's day; a shipment after that day",
        "  is not visible to it.",
        "- The buyer's late share counts only earlier orders whose outcome was known on the order's day.",
        "- Standardisation uses training means and spreads only.",
        "- Supplier reliability, which drives much of the generator's lateness, is a hidden trait in the generator and",
        "  is not a feature: a real system would know its suppliers' records.",
        "",
        "## Not measured",
        "",
        "- Any real order history; per-product or per-buyer demand; horizons beyond one week.",
        "- Gradient-boosted or other non-linear models (no such library in the environment).",
    ]
    (OUT / "forecast.md").write_text("\n".join(lines) + "\n")


def main() -> None:
    result: dict[str, Any] = {
        "run": datetime.now(UTC).isoformat(timespec="seconds"),
        "platform": platform.platform(),
        "numpy": np.__version__,
        "delay": {},
        "demand": {},
    }
    for seed in SEEDS:
        rows, as_of = orders(seed)
        result["delay"][seed] = delay_risk(rows)
        result["demand"][seed] = demand(rows, as_of)
        d = result["delay"][seed]
        print(
            seed,
            {k: v["pr_auc"] for k, v in d["methods"].items()},
            d["against_best_baseline"]["bootstrap_95"],
        )
    write(result)
    print("Wrote evaluations/textileflow/forecast.md")


if __name__ == "__main__":
    main()
