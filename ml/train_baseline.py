"""Fast, CPU-only baseline: TF-IDF (word + char n-grams) -> one logistic regression per category.

    python -m ml.train_baseline

Why keep it even after the transformer exists? (1) it is the honest baseline a
transformer must beat, (2) it trains in seconds, (3) it runs anywhere.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion

from .labels import CATEGORIES, UNKNOWN
from .metrics import tune_thresholds


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="ml/data/processed")
    ap.add_argument("--out", default="models/tfidf.joblib")
    a = ap.parse_args()

    train = pd.read_csv(Path(a.data) / "train.csv")
    val = pd.read_csv(Path(a.data) / "val.csv")

    vec = FeatureUnion([
        ("word", TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True)),
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=3, sublinear_tf=True, max_features=200_000)),
    ])
    Xtr = vec.fit_transform(train["text"])
    Xva = vec.transform(val["text"])

    models = {}
    for c in CATEGORIES:
        known = (train[c] != UNKNOWN).values
        y = train.loc[known, c].astype(int).values
        if y.sum() < 5 or (1 - y).sum() < 5:
            print(f"[{c}] skipped - not enough positives/negatives ({y.sum()} pos / {(1 - y).sum()} neg)")
            continue
        clf = LogisticRegression(C=4.0, class_weight="balanced", max_iter=2000, solver="liblinear")
        models[c] = clf.fit(Xtr[known], y)
        print(f"[{c}] trained on {known.sum()} rows ({y.sum()} positive)")

    scores = np.zeros((len(val), len(CATEGORIES)))
    for j, c in enumerate(CATEGORIES):
        if c in models:
            scores[:, j] = models[c].predict_proba(Xva)[:, 1]
    thresholds = tune_thresholds(val[CATEGORIES].values, scores)
    print("tuned thresholds (on validation only):", thresholds)

    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(dict(vectorizer=vec, models=models, thresholds=thresholds,
                     trained_at=datetime.now(timezone.utc).isoformat(), n_train=len(train)), a.out)
    print("saved ->", a.out)


if __name__ == "__main__":
    main()
