"""Metrics that respect unknown (-1) labels."""
from __future__ import annotations

from typing import Dict, List

import numpy as np

from .labels import CATEGORIES, UNKNOWN


def _prf(tp: int, fp: int, fn: int):
    p = tp / (tp + fp) if (tp + fp) else 0.0
    r = tp / (tp + fn) if (tp + fn) else 0.0
    f = 2 * p * r / (p + r) if (p + r) else 0.0
    return p, r, f


def compute_metrics(y_true: np.ndarray, scores: np.ndarray, thresholds: Dict[str, float]) -> Dict:
    """Per-category precision/recall/F1 using only rows whose label is known.

    y_true : (n, 5) array with values in {1, 0, -1}
    scores : (n, 5) array of probabilities / scores
    """
    out: Dict = {}
    f1s: List[float] = []
    for j, cat in enumerate(CATEGORIES):
        known = y_true[:, j] != UNKNOWN
        yt = y_true[known, j].astype(int)
        yp = (scores[known, j] >= thresholds.get(cat, 0.5)).astype(int)
        tp = int(((yt == 1) & (yp == 1)).sum())
        fp = int(((yt == 0) & (yp == 1)).sum())
        fn = int(((yt == 1) & (yp == 0)).sum())
        tn = int(((yt == 0) & (yp == 0)).sum())
        p, r, f = _prf(tp, fp, fn)
        out[cat] = dict(precision=p, recall=r, f1=f, tp=tp, fp=fp, fn=fn, tn=tn,
                        n_known=int(known.sum()), n_pos=int((yt == 1).sum()),
                        false_positive_rate=fp / (fp + tn) if (fp + tn) else 0.0,
                        threshold=thresholds.get(cat, 0.5))
        if (yt == 1).sum() > 0 and (yt == 0).sum() > 0:
            f1s.append(f)
    out["macro_f1"] = float(np.mean(f1s)) if f1s else 0.0
    return out


def tune_thresholds(y_true: np.ndarray, scores: np.ndarray, default: float = 0.5) -> Dict[str, float]:
    """Pick the F1-maximising threshold per category on a validation set."""
    thr: Dict[str, float] = {}
    for j, cat in enumerate(CATEGORIES):
        known = y_true[:, j] != UNKNOWN
        yt = y_true[known, j].astype(int)
        if (yt == 1).sum() < 3 or (yt == 0).sum() < 3:
            thr[cat] = default
            continue
        best_t, best_f = default, -1.0
        for t in np.arange(0.05, 0.96, 0.01):
            yp = (scores[known, j] >= t).astype(int)
            tp = int(((yt == 1) & (yp == 1)).sum())
            fp = int(((yt == 0) & (yp == 1)).sum())
            fn = int(((yt == 1) & (yp == 0)).sum())
            f = _prf(tp, fp, fn)[2]
            if f > best_f:
                best_f, best_t = f, float(round(t, 2))
        thr[cat] = best_t
    return thr
