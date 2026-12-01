"""Evaluate every available system on the held-out TEST split and write reports/METRICS.md.

    python -m ml.evaluate
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .labels import CATEGORIES
from .metrics import compute_metrics
from .predictors import available


def table(m: dict) -> str:
    rows = ["| category | precision | recall | F1 | FPR | TP | FP | FN | TN | n_pos |", "|---|---|---|---|---|---|---|---|---|---|"]
    for c in CATEGORIES:
        r = m[c]
        rows.append(f"| {c} | {r['precision']:.2f} | {r['recall']:.2f} | {r['f1']:.2f} | {r['false_positive_rate']:.3f} | "
                    f"{r['tp']} | {r['fp']} | {r['fn']} | {r['tn']} | {r['n_pos']} |")
    rows.append(f"| **macro-F1** | | | **{m['macro_f1']:.3f}** | | | | | | |")
    return "\n".join(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="ml/data/processed")
    ap.add_argument("--out", default="reports")
    a = ap.parse_args()

    test = pd.read_csv(Path(a.data) / "test.csv")
    y = test[CATEGORIES].values
    systems = available()
    results, md = {}, [
        "# Evaluation report", "",
        f"Held-out test split: **{len(test)}** rows, grouped so no sentence/template/question appears in training.",
        "Thresholds were tuned on the *validation* split only, never on test.", "",
        "> **Read this carefully.** Rows with `source = synthetic` come from a generator I wrote, so high scores on "
        "them prove the pipeline works, **not** that the model generalises. Quote real-data numbers "
        "(truthfulqa, civil_comments, crows_pairs, ai4privacy) when you talk about performance.", "",
    ]

    for name, pred in systems.items():
        scores = pred.predict_scores(test["text"].tolist())
        overall = compute_metrics(y, scores, pred.thresholds)
        results[name] = {"overall": overall, "by_source": {}}
        md += [f"## {name}", "", table(overall), ""]
        for src, idx in test.groupby("source").groups.items():
            ii = test.index.get_indexer(idx)
            results[name]["by_source"][src] = compute_metrics(y[ii], scores[ii], pred.thresholds)
        src_rows = ["| source | " + " | ".join(CATEGORIES) + " |", "|---|" + "---|" * len(CATEGORIES)]
        for src, m in results[name]["by_source"].items():
            cells = [f"{m[c]['f1']:.2f} (n+={m[c]['n_pos']})" if m[c]["n_pos"] else "n/a" for c in CATEGORIES]
            src_rows.append(f"| {src} | " + " | ".join(cells) + " |")
        md += ["F1 by data source:", "", *src_rows, ""]

    md += ["## Summary (macro-F1)", "", "| system | macro-F1 |", "|---|---|"]
    md += [f"| {n} | {r['overall']['macro_f1']:.3f} |" for n, r in results.items()]
    out = Path(a.out); out.mkdir(exist_ok=True)
    (out / "METRICS.md").write_text("\n".join(md), encoding="utf-8")
    (out / "metrics.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
