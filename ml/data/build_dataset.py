"""Build leak-free train/val/test splits.

    python -m ml.data.build_dataset --seed-csv healthcare.csv                 # offline sources only
    python -m ml.data.build_dataset --seed-csv healthcare.csv --sources all   # + real public datasets

Pipeline: load sources -> normalise text -> drop empty -> merge exact duplicates
(drop them if labels contradict) -> add weak PII negatives -> GROUP split
(whole groups go to one split) -> assert zero leakage -> write CSVs + report.
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd
from sklearn.model_selection import GroupShuffleSplit

from ..labels import CATEGORIES, UNKNOWN
from . import sources as S


def normalise_key(text: str) -> str:
    return re.sub(r"\s+", " ", str(text)).strip().lower()


def merge_duplicates(df: pd.DataFrame):
    """One row per unique text. Contradicting known labels -> drop the text entirely."""
    df = df.copy()
    df["text"] = df["text"].astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
    df = df[df["text"].str.len() >= 8]
    df["key"] = df["text"].map(normalise_key)
    n_before = len(df)
    conflict_keys = set()
    merged = {}
    for c in CATEGORIES:
        v = df[c].where(df[c] != UNKNOWN)
        g = v.groupby(df["key"]).agg(["min", "max"])
        conflict_keys |= set(g.index[(g["min"].notna()) & (g["min"] != g["max"])])
        merged[c] = g["max"].fillna(UNKNOWN).astype(int)
    first = df.drop_duplicates("key").set_index("key")
    for c in CATEGORIES:
        first[c] = merged[c]
    first = first.drop(index=list(conflict_keys)).reset_index()
    return first, dict(rows_before=n_before, rows_after=len(first), conflicts_dropped=len(conflict_keys))


def group_split(df: pd.DataFrame, test=0.15, val=0.15, seed=42):
    gss = GroupShuffleSplit(n_splits=1, test_size=test, random_state=seed)
    trainval_idx, test_idx = next(gss.split(df, groups=df["group"]))
    trainval, test_df = df.iloc[trainval_idx], df.iloc[test_idx]
    gss2 = GroupShuffleSplit(n_splits=1, test_size=val / (1 - test), random_state=seed)
    tr_idx, va_idx = next(gss2.split(trainval, groups=trainval["group"]))
    return trainval.iloc[tr_idx], trainval.iloc[va_idx], test_df


def assert_no_leakage(train, val, test):
    sets = {n: (set(d["key"]), set(d["group"])) for n, d in [("train", train), ("val", val), ("test", test)]}
    for a, b in [("train", "val"), ("train", "test"), ("val", "test")]:
        assert not (sets[a][0] & sets[b][0]), f"identical texts shared by {a} and {b}"
        assert not (sets[a][1] & sets[b][1]), f"groups shared by {a} and {b}"
    # soft check: same sentence with only digits changed
    d = lambda df: set(df["key"].str.replace(r"\d+", "#", regex=True))
    return len(d(train) & d(test))


def coverage_table(df: pd.DataFrame) -> str:
    rows = ["| category | positive | negative | unknown |", "|---|---|---|---|"]
    for c in CATEGORIES:
        rows.append(f"| {c} | {(df[c] == 1).sum()} | {(df[c] == 0).sum()} | {(df[c] == UNKNOWN).sum()} |")
    return "\n".join(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed-csv", default="healthcare.csv", help="your original healthcare.csv")
    ap.add_argument("--sources", default="offline",
                    help="comma list of: " + ",".join(S.SOURCES) + " | 'offline' | 'all'")
    ap.add_argument("--out", default="ml/data/processed")
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()

    names = S.OFFLINE if a.sources == "offline" else list(S.SOURCES) if a.sources == "all" else a.sources.split(",")
    frames = []
    for name in names:
        try:
            df = S.SOURCES[name](path=a.seed_csv)
            print(f"[{name}] loaded {len(df)} rows")
            frames.append(df)
        except Exception as e:  # keep going: one broken download must not kill the build
            print(f"[{name}] SKIPPED: {type(e).__name__}: {e}")
    if not frames:
        raise SystemExit("No sources loaded.")

    df = pd.concat(frames, ignore_index=True)
    df, dup = merge_duplicates(df)
    df = S.add_weak_pii_negatives(df)
    train, val, test = group_split(df, seed=a.seed)
    near = assert_no_leakage(train, val, test)

    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    cols = ["text", "source", "group"] + CATEGORIES
    for n, d in [("train", train), ("val", val), ("test", test)]:
        d[cols].to_csv(out / f"{n}.csv", index=False)

    report = [
        "# Dataset report", "",
        f"- sources: {', '.join(names)}",
        f"- rows before dedup: {dup['rows_before']} -> after: {dup['rows_after']} "
        f"({dup['conflicts_dropped']} contradictory texts dropped)",
        f"- split (grouped): train {len(train)} / val {len(val)} / test {len(test)}",
        f"- leakage check: identical texts across splits = 0, shared groups = 0, "
        f"digit-normalised near-duplicates train/test = {near}", "",
        "## Label coverage (all splits)", coverage_table(df), "",
        "## Rows per source", df["source"].value_counts().to_string(), "",
        "## Test-split coverage", coverage_table(test),
    ]
    (out / "dataset_report.md").write_text("\n".join(report), encoding="utf-8")
    print("\n".join(report))


if __name__ == "__main__":
    main()
