"""One interface for every detector: predict_scores(texts) -> (n, 5) array in CATEGORIES order."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List

import numpy as np

from . import rules
from .labels import CATEGORIES

MODELS_DIR = Path(__file__).resolve().parent.parent / "models"


class RulesPredictor:
    name = "rules"
    thresholds: Dict[str, float] = {c: 0.5 for c in CATEGORIES}

    def predict_scores(self, texts: List[str]) -> np.ndarray:
        return np.array([[rules.score_text(t)[c] for c in CATEGORIES] for t in texts], dtype=float)


class TfidfPredictor:
    name = "tfidf"

    def __init__(self, path: Path):
        import joblib
        b = joblib.load(path)
        self.vectorizer, self.models, self.thresholds = b["vectorizer"], b["models"], b["thresholds"]

    def predict_scores(self, texts: List[str]) -> np.ndarray:
        X = self.vectorizer.transform(texts)
        out = np.zeros((len(texts), len(CATEGORIES)))
        for j, c in enumerate(CATEGORIES):
            if c in self.models:
                out[:, j] = self.models[c].predict_proba(X)[:, 1]
        return out


class TransformerPredictor:
    name = "transformer"

    def __init__(self, directory: Path):
        import torch
        from transformers import AutoTokenizer
        from .modeling import MultiLabelModel
        self.torch = torch
        meta = json.loads((directory / "meta.json").read_text())
        self.thresholds, self.max_len = meta["thresholds"], meta["max_len"]
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.tokenizer = AutoTokenizer.from_pretrained(directory)
        self.model = MultiLabelModel.load(directory).to(self.device).eval()

    def predict_scores(self, texts: List[str], batch_size: int = 32) -> np.ndarray:
        outs = []
        with self.torch.no_grad():
            for i in range(0, len(texts), batch_size):
                enc = self.tokenizer(texts[i:i + batch_size], padding=True, truncation=True,
                                     max_length=self.max_len, return_tensors="pt").to(self.device)
                outs.append(self.torch.sigmoid(self.model(**enc)).cpu().numpy())
        return np.concatenate(outs) if outs else np.zeros((0, len(CATEGORIES)))


class HybridPredictor:
    """Model for hallucination/bias/toxicity/fraud; regex (OR model) for PII.
    Deterministic regex is more reliable than any classifier for structured identifiers."""

    def __init__(self, base):
        self.base = base
        self.name = f"hybrid({base.name})"
        self.thresholds = dict(base.thresholds)
        self.thresholds["pii"] = 0.5
        self._pii = CATEGORIES.index("pii")

    def predict_scores(self, texts: List[str]) -> np.ndarray:
        s = self.base.predict_scores(texts)
        regex = np.array([1.0 if rules.find_pii(t) else 0.0 for t in texts])
        # keep the model's PII score only when it is above its own threshold, otherwise regex decides
        model_pii = np.where(s[:, self._pii] >= self.base.thresholds.get("pii", 0.5), s[:, self._pii], 0.0)
        s[:, self._pii] = np.maximum(regex, model_pii)
        return s


def available(models_dir: Path = MODELS_DIR) -> Dict[str, object]:
    """Return every predictor that can actually be loaded, keyed by name."""
    found: Dict[str, object] = {"rules": RulesPredictor()}
    if (models_dir / "tfidf.joblib").exists():
        found["tfidf"] = TfidfPredictor(models_dir / "tfidf.joblib")
        found["hybrid(tfidf)"] = HybridPredictor(found["tfidf"])
    if (models_dir / "transformer" / "meta.json").exists():
        try:
            found["transformer"] = TransformerPredictor(models_dir / "transformer")
            found["hybrid(transformer)"] = HybridPredictor(found["transformer"])
        except Exception as e:  # torch/transformers not installed on this machine
            print(f"[predictors] transformer present but not loadable: {e}")
    return found


def load_predictor(kind: str = "auto", models_dir: Path = MODELS_DIR):
    """auto = best available model wrapped in the PII-regex hybrid; falls back to rules."""
    found = available(models_dir)
    if kind == "auto":
        for k in ("hybrid(transformer)", "hybrid(tfidf)", "rules"):
            if k in found:
                return found[k]
    if kind in found:
        return found[kind]
    raise ValueError(f"predictor '{kind}' not available; have {list(found)}")
