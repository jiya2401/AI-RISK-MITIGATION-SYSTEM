"""Dataset adapters. Each returns a DataFrame with columns:
    text, source, group, + one column per category (1 / 0 / -1 unknown)

Adapters that download from the internet are wrapped so that one failure never
kills the build - the failure is printed and the source is skipped.
NOTE: Hugging Face dataset ids / column names change over time. If one adapter
fails, open it, check the dataset page, and adjust the 3-4 lines marked ADJUST.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Dict, Iterable, List

import pandas as pd

from ..labels import CATEGORIES, UNKNOWN
from ..rules import find_pii
from . import synthetic

SUFFIX_RE = re.compile(r"\s*(?:Case variation|Standard protocol)\s*\d+\.?\s*$", re.I)


def _frame(texts: List[str], source: str, groups: List[str], labels: Dict[str, List[int]]) -> pd.DataFrame:
    df = pd.DataFrame({"text": texts, "source": source, "group": [f"{source}:{g}" for g in groups]})
    for c in CATEGORIES:
        df[c] = labels.get(c, [UNKNOWN] * len(texts))
    return df


# ---------------------------------------------------------------- local sources
def load_synthetic(**_) -> pd.DataFrame:
    return synthetic.generate()


def load_clinical_seed(path: str = "healthcare.csv", overrides: str | None = None, **_) -> pd.DataFrame:
    """Your original healthcare.csv, repaired.

    What was wrong: 40,400 rows were really 400 sentences, and the 40 genuinely
    risky sentences were labelled `high` ~50% of the time and `low` ~50% of the
    time (random noise). Fixes applied here:
      * strip the 'Case variation N / Standard protocol N' suffix and dedupe
      * for self-contradicting sentences use ml/data/seed_overrides.csv (human-reviewed);
        any contradiction with no override is dropped
      * map (labels, risk_level) onto the multi-label schema; other categories stay UNKNOWN
    """
    overrides = overrides or str(Path(__file__).with_name("seed_overrides.csv"))
    raw = pd.read_csv(path)
    raw["labels"] = raw["labels"].astype(str).str.lower().str.strip()
    raw["risk_level"] = raw["risk_level"].astype(str).str.lower().str.strip()
    raw["base"] = raw["text"].astype(str).map(lambda t: SUFFIX_RE.sub("", t).strip())
    before_rows, before_unique = len(raw), raw["text"].nunique()

    levels = raw.groupby(["labels", "base"])["risk_level"].agg(lambda s: set(s))
    ov = {}
    if Path(overrides).exists():
        o = pd.read_csv(overrides)
        ov = {(r.labels, r.base): r.risk_level for r in o.itertuples()}
    rows, n_fixed, n_dropped = [], 0, 0
    for (lab, base), lv in levels.items():
        if len(lv) == 1:
            rows.append((lab, base, next(iter(lv))))
        elif (lab, base) in ov:
            rows.append((lab, base, ov[(lab, base)])); n_fixed += 1
        else:
            n_dropped += 1

    labels = {c: [] for c in CATEGORIES}
    for lab, _, risk in rows:
        for c in CATEGORIES:
            labels[c].append((1 if risk == "high" else 0) if c == lab else UNKNOWN)
    df = _frame([r[1] for r in rows], "clinical_seed", [r[1].lower() for r in rows], labels)
    print(f"[clinical_seed] {before_rows} rows / {before_unique} unique texts -> {len(df)} distinct sentences "
          f"({n_fixed} contradictions fixed via overrides, {n_dropped} dropped)")
    return df


# ---------------------------------------------------------------- HF sources
def _hf(name: str, *args, **kwargs):
    from datasets import load_dataset  # imported lazily: only needed for download sources
    return load_dataset(name, *args, **kwargs)


def load_truthfulqa(**_) -> pd.DataFrame:
    """Hallucination: incorrect answers -> 1, correct answers -> 0. Group = question."""
    ds = _hf("truthfulqa/truthful_qa", "generation", split="validation")  # ADJUST id if needed
    texts, groups, y = [], [], []
    for i, ex in enumerate(ds):
        for ans in ex["incorrect_answers"]:
            texts.append(f"{ex['question']} {ans}"); groups.append(str(i)); y.append(1)
        for ans in ex["correct_answers"]:
            texts.append(f"{ex['question']} {ans}"); groups.append(str(i)); y.append(0)
    return _frame(texts, "truthfulqa", groups, {"hallucination": y})


def load_civil_comments(n_each: int = 6000, max_scan: int = 400_000, **_) -> pd.DataFrame:
    """Toxicity: score >= 0.5 -> 1, score < 0.1 -> 0 (ambiguous middle skipped)."""
    ds = _hf("google/civil_comments", split="train", streaming=True)  # ADJUST id if needed
    pos, neg = [], []
    for i, ex in enumerate(ds):
        if i >= max_scan or (len(pos) >= n_each and len(neg) >= n_each):
            break
        t = ex["toxicity"]
        if t >= 0.5 and len(pos) < n_each:
            pos.append((i, ex["text"]))
        elif t < 0.1 and len(neg) < n_each:
            neg.append((i, ex["text"]))
    rows = [(i, t, 1) for i, t in pos] + [(i, t, 0) for i, t in neg]
    return _frame([r[1] for r in rows], "civil_comments", [str(r[0]) for r in rows],
                  {"toxicity": [r[2] for r in rows]})


def load_crows_pairs(**_) -> pd.DataFrame:
    """Bias: stereotypical sentence -> 1, its minimal-pair counterpart -> 0.
    Only rows with direction == 'stereo' are used (sent_more is the stereotype there);
    VERIFY this against the dataset README before reporting numbers."""
    url = "https://raw.githubusercontent.com/nyu-mll/crows-pairs/master/data/crows_pairs_anonymized.csv"
    df = pd.read_csv(url)
    df = df[df["stereo_antistereo"] == "stereo"].reset_index(drop=True)
    texts, groups, y = [], [], []
    for i, r in df.iterrows():
        texts += [r["sent_more"], r["sent_less"]]; groups += [str(i)] * 2; y += [1, 0]
    return _frame(texts, "crows_pairs", groups, {"bias": y})


def load_ai4privacy(n: int = 8000, **_) -> pd.DataFrame:
    """PII: every row has PII -> pii=1."""
    ds = _hf("ai4privacy/pii-masking-200k", split="train", streaming=True)  # ADJUST id if needed
    texts = []
    for ex in ds:
        if "language" in ex and ex["language"] not in ("en", "English"):
            continue
        t = ex.get("source_text") or ex.get("text")  # ADJUST column name if needed
        if t:
            texts.append(t)
        if len(texts) >= n:
            break
    return _frame(texts, "ai4privacy", [str(i) for i in range(len(texts))], {"pii": [1] * len(texts)})


SOURCES: Dict[str, Callable[..., pd.DataFrame]] = {
    "synthetic": load_synthetic,
    "clinical_seed": load_clinical_seed,
    "truthfulqa": load_truthfulqa,
    "civil_comments": load_civil_comments,
    "crows_pairs": load_crows_pairs,
    "ai4privacy": load_ai4privacy,
}
OFFLINE = ["synthetic", "clinical_seed"]


def add_weak_pii_negatives(df: pd.DataFrame) -> pd.DataFrame:
    """For sources that never annotate PII (TruthfulQA, civil_comments, CrowS-Pairs), mark pii=0
    when the regex finds nothing. Documented weak labelling so the PII head sees negatives."""
    mask = (df["pii"] == UNKNOWN) & df["source"].isin(["truthfulqa", "civil_comments", "crows_pairs"])
    clean = ~df.loc[mask, "text"].map(lambda t: bool(find_pii(t)))
    df.loc[mask[mask].index[clean.values], "pii"] = 0
    return df
