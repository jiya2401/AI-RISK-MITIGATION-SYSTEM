"""Fine-tune a small transformer for multi-label risk detection.

Run on a GPU (free Colab T4 is enough):
    pip install -r requirements-train.txt
    python -m ml.train_transformer --model distilroberta-base --epochs 4

Model choices: distilroberta-base (fast, safe default), microsoft/deberta-v3-small (usually
more accurate, needs sentencepiece), emilyalsentzer/Bio_ClinicalBERT (clinical-notes mode).
"""
from __future__ import annotations

import argparse
import json
import random
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch.utils.data import DataLoader
from transformers import AutoModel, AutoTokenizer, get_linear_schedule_with_warmup

from .labels import CATEGORIES, UNKNOWN
from .metrics import compute_metrics, tune_thresholds
from .modeling import MultiLabelModel, masked_bce


def seed_everything(s: int):
    random.seed(s); np.random.seed(s); torch.manual_seed(s); torch.cuda.manual_seed_all(s)


def make_loader(df: pd.DataFrame, tok, max_len: int, batch_size: int, shuffle: bool):
    items = list(zip(df["text"].tolist(), df[CATEGORIES].values.astype("float32")))

    def collate(batch):
        enc = tok([t for t, _ in batch], padding=True, truncation=True, max_length=max_len, return_tensors="pt")
        enc["labels"] = torch.tensor(np.stack([y for _, y in batch]))
        return enc

    return DataLoader(items, batch_size=batch_size, shuffle=shuffle, collate_fn=collate)


@torch.no_grad()
def predict(model, loader, device):
    model.eval()
    probs, ys = [], []
    for batch in loader:
        labels = batch.pop("labels")
        logits = model(**{k: v.to(device) for k, v in batch.items()})
        probs.append(torch.sigmoid(logits).cpu().numpy()); ys.append(labels.numpy())
    return np.concatenate(ys), np.concatenate(probs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="distilroberta-base")
    ap.add_argument("--data", default="ml/data/processed")
    ap.add_argument("--out", default="models/transformer")
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--max-len", type=int, default=128)
    ap.add_argument("--lr", type=float, default=3e-5)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args()

    seed_everything(a.seed)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print("device:", device)
    train = pd.read_csv(Path(a.data) / "train.csv")
    val = pd.read_csv(Path(a.data) / "val.csv")

    tok = AutoTokenizer.from_pretrained(a.model)
    model = MultiLabelModel(AutoModel.from_pretrained(a.model)).to(device)
    tr_loader = make_loader(train, tok, a.max_len, a.batch_size, True)
    va_loader = make_loader(val, tok, a.max_len, a.batch_size, False)

    # class imbalance: pos_weight = neg/pos per category, using known labels only, clipped to [1, 10]
    pw = []
    for c in CATEGORIES:
        k = train[c] != UNKNOWN
        pos, neg = (train.loc[k, c] == 1).sum(), (train.loc[k, c] == 0).sum()
        pw.append(float(np.clip(neg / max(pos, 1), 1.0, 10.0)))
    pos_weight = torch.tensor(pw, device=device)

    opt = torch.optim.AdamW(model.parameters(), lr=a.lr, weight_decay=0.01)
    total = len(tr_loader) * a.epochs
    sched = get_linear_schedule_with_warmup(opt, int(0.1 * total), total)
    scaler = torch.amp.GradScaler("cuda", enabled=device.type == "cuda")

    best, t0 = -1.0, time.time()
    for epoch in range(1, a.epochs + 1):
        model.train()
        running = 0.0
        for step, batch in enumerate(tr_loader, 1):
            labels = batch.pop("labels").to(device)
            batch = {k: v.to(device) for k, v in batch.items()}
            with torch.autocast(device_type=device.type, enabled=device.type == "cuda"):
                loss = masked_bce(model(**batch).float(), labels, pos_weight)
            opt.zero_grad()
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(opt); scaler.update(); sched.step()
            running += loss.item()
        yv, pv = predict(model, va_loader, device)
        thr = tune_thresholds(yv, pv)
        m = compute_metrics(yv, pv, thr)
        print(f"epoch {epoch}: train_loss={running / len(tr_loader):.4f}  val_macro_F1={m['macro_f1']:.3f}  "
              f"per-class F1={ {c: round(m[c]['f1'], 2) for c in CATEGORIES} }")
        if m["macro_f1"] > best:  # model selection uses VALIDATION only; test is touched once, in evaluate.py
            best = m["macro_f1"]
            out = Path(a.out)
            model.save(out); tok.save_pretrained(out)
            (out / "meta.json").write_text(json.dumps(
                dict(base_model=a.model, max_len=a.max_len, thresholds=thr, val_macro_f1=best,
                     epochs=a.epochs, lr=a.lr, seed=a.seed, categories=CATEGORIES), indent=2))
            print(f"  saved best model -> {out}")
    print(f"done in {(time.time() - t0) / 60:.1f} min, best val macro-F1 = {best:.3f}")


if __name__ == "__main__":
    main()
