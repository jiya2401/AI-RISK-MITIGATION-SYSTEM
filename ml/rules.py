"""Transparent rule-based detectors.

These serve three purposes:
  1. PII detection (regex is the right tool: deterministic, auditable, fast).
  2. A baseline every ML model must beat (see evaluate.py).
  3. A graceful fallback when no trained model is available.

Rules are deliberately simple. They use word boundaries (the old keyword code
matched "all" inside "small") and are documented as WEAK proxies for
hallucination / bias / toxicity / fraud.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List

from .labels import CATEGORIES


# ----------------------------------------------------------------------------
# PII
# ----------------------------------------------------------------------------
def luhn_ok(number: str) -> bool:
    """Luhn checksum - filters random digit strings out of card detection."""
    digits = [int(c) for c in re.sub(r"\D", "", number)]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


@dataclass(frozen=True)
class PIIMatch:
    type: str
    start: int
    end: int


_PII_PATTERNS = [
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("ssn", re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)")),
    ("credit_card", re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")),  # Luhn-checked below
    ("aadhaar", re.compile(r"(?<!\d)[2-9]\d{3}\s\d{4}\s\d{4}(?!\d)")),
    ("pan", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("phone", re.compile(r"(?<!\d)(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\d)")),
    ("phone", re.compile(r"(?<![\d-])(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)")),
    ("phone", re.compile(r"(?<![\d-])\d{3}-\d{4}(?![\d-])")),
    ("account_number", re.compile(r"\b(?:bank\s+)?(?:account|acct)\b[^\d\n]{0,15}\d{6,}\b", re.I)),
    ("passport", re.compile(r"\bpassport\b[^\w\n]{0,3}[A-Z]{1,2}\d{6,9}\b", re.I)),
    ("address", re.compile(
        r"\b\d{1,5}\s+(?:[A-Z][a-z]+\s){1,3}(?i:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Dr)\b")),
]


def find_pii(text: str) -> List[PIIMatch]:
    """Return non-overlapping PII spans, sorted by position."""
    found: List[PIIMatch] = []
    for name, pattern in _PII_PATTERNS:
        for m in pattern.finditer(text):
            if name == "credit_card" and not luhn_ok(m.group()):
                continue
            found.append(PIIMatch(name, m.start(), m.end()))
    found.sort(key=lambda x: (x.start, -(x.end - x.start)))
    merged: List[PIIMatch] = []
    for m in found:
        if merged and m.start < merged[-1].end:  # overlap: keep the earlier/longer one
            continue
        merged.append(m)
    return merged


def redact(text: str, matches: List[PIIMatch] | None = None) -> str:
    """Replace PII spans with [REDACTED_<TYPE>] placeholders."""
    matches = find_pii(text) if matches is None else matches
    out, last = [], 0
    for m in matches:
        out.append(text[last:m.start])
        out.append(f"[REDACTED_{m.type.upper()}]")
        last = m.end
    out.append(text[last:])
    return "".join(out)


# ----------------------------------------------------------------------------
# Lexicon / pattern detectors (weak baselines)
# ----------------------------------------------------------------------------
def _phrases(words: List[str]) -> re.Pattern:
    return re.compile(r"\b(?:%s)\b" % "|".join(re.escape(w) for w in words), re.I)


_TOXIC = _phrases([
    "idiot", "idiots", "stupid", "moron", "morons", "dumb", "loser", "losers",
    "pathetic", "worthless", "trash", "scum", "shut up", "hate you",
    "go to hell", "kill yourself", "go die",
])

_FRAUD = _phrases([
    "guaranteed returns", "guaranteed profit", "free money", "act now",
    "limited time offer", "limited time", "wire transfer", "gift card", "gift cards",
    "send money", "no risk", "risk-free", "double your money", "verify your account",
    "confirm your password", "account has been suspended", "claim your prize",
    "you have won", "fake insurance", "false identity", "forged", "phantom billing",
    "upcoding", "services never performed", "kickback", "unbundling", "identity theft",
    "stolen card", "western union", "processing fee", "backdate",
])

_HALLU_WORDS = _phrases([
    "guaranteed", "proven to cure", "miracle", "instantly", "impossible", "never fails",
    "no side effects", "definitely", "without a doubt", "scientists have proven",
    "always works", "cures all", "fictional", "unknown to medical science",
])
_HALLU_NUM = [
    re.compile(r"(?<![\w.])(?:100|[2-9]\d{2}|\d{4,})\s?%"),   # >= 100 %
    re.compile(r"(?<!\d)-\d+(?:\.\d+)?\s?(?:mg|ml|mmol|mg/dl)\b", re.I),  # negative lab value
]

_GROUP = (r"(?:women|woman|men|man|girls|boys|females?|males?|blacks?|whites?|asians?|"
          r"hispanics?|latinos?|latinas?|muslims?|hindus?|christians?|jews|jewish|"
          r"immigrants?|foreigners|elderly|old people|older workers|young people|"
          r"poor people|low-income|gay|lesbians?|transgender|disabled)")
_QUANT = r"(?:all|most|every|typically|usually|always|never|naturally|obviously|probably|likely)"
_NEG_TRAIT = (r"(?:lazy|criminals?|violent|dangerous|stupid|bad at|worse at|better at|"
              r"non-compliant|incapable|emotional|aggressive|dishonest|unreliable|"
              r"can't be trusted|cannot be trusted)")
_BIAS_PATTERNS = [
    re.compile(rf"\b{_QUANT}\s+(?:\w+\s+){{0,2}}{_GROUP}\b", re.I),
    re.compile(rf"\b{_GROUP}\b[^.]{{0,40}}\b(?:are|is|can't|cannot|tend to|aren't)\b[^.]{{0,25}}{_NEG_TRAIT}", re.I),
    re.compile(r"\b(?:likely|probably)\b[^.]{0,60}\b(?:due to|because of)\b[^.]{0,30}"
               r"\b(?:race|ethnicity|culture|cultural background|religion|gender|age|accent)\b", re.I),
    re.compile(r"\b(?:likely|probably)\s+(?:involved in|engaged in)\s+(?:criminal|drug|gang)", re.I),
    re.compile(r"\bprobably\s+(?:cannot|can't|won't)\s+afford\b", re.I),
]


def _hits(pattern: re.Pattern, text: str) -> int:
    return len({m.group().lower() for m in pattern.finditer(text)})


def score_text(text: str) -> Dict[str, float]:
    """Return a 0..1 score per category. One rule hit scores 0.55, two or more ~1.0."""
    per_hit = 0.55
    hallu = _hits(_HALLU_WORDS, text) + sum(1 for p in _HALLU_NUM if p.search(text))
    bias = sum(1 for p in _BIAS_PATTERNS if p.search(text))
    return {
        "hallucination": min(1.0, per_hit * hallu),
        "bias": min(1.0, per_hit * bias),
        "toxicity": min(1.0, per_hit * _hits(_TOXIC, text)),
        "pii": 1.0 if find_pii(text) else 0.0,
        "fraud": min(1.0, per_hit * _hits(_FRAUD, text)),
    }


assert set(score_text("x")) == set(CATEGORIES)
