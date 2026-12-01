"""Multi-label transformer head with MASKED loss (unknown labels are ignored)."""
from __future__ import annotations

import json
from pathlib import Path

import torch
import torch.nn.functional as F
from torch import nn
from transformers import AutoModel

from .labels import CATEGORIES


class MultiLabelModel(nn.Module):
    def __init__(self, encoder: nn.Module, n_labels: int = len(CATEGORIES), dropout: float = 0.2):
        super().__init__()
        self.encoder = encoder
        self.drop = nn.Dropout(dropout)
        self.head = nn.Linear(encoder.config.hidden_size, n_labels)

    def forward(self, input_ids, attention_mask, **_):
        h = self.encoder(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state
        m = attention_mask.unsqueeze(-1).float()
        pooled = (h * m).sum(1) / m.sum(1).clamp(min=1.0)  # mean pooling works for any encoder
        return self.head(self.drop(pooled))                  # raw logits

    # --- persistence: encoder via save_pretrained (so serving needs no internet), head via torch.save
    def save(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.encoder.save_pretrained(directory)
        torch.save(self.head.state_dict(), directory / "head.pt")

    @classmethod
    def load(cls, directory: Path) -> "MultiLabelModel":
        model = cls(AutoModel.from_pretrained(directory))
        model.head.load_state_dict(torch.load(directory / "head.pt", map_location="cpu"))
        return model


def masked_bce(logits, labels, pos_weight=None):
    """Binary cross-entropy that ignores entries where label == -1."""
    mask = (labels >= 0).float()
    loss = F.binary_cross_entropy_with_logits(logits, labels.clamp(min=0), pos_weight=pos_weight, reduction="none")
    return (loss * mask).sum() / mask.sum().clamp(min=1.0)
