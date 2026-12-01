"""Risk-analysis API. Drop-in replacement for ml_service_fastapi.py.

Run from the repo root:
    uvicorn ml.service.app:app --port 8000

Backward compatible: /analyze still returns hallucination_risk, bias_risk, toxicity_risk,
pii_leak, fraud_risk, confidence_score, ml_prediction, processing_time_ms - so the Node
backend (routes/chat.js) works unchanged. New fields: scores, pii_types, redacted_text,
model_version, thresholds.

Env vars:
    RISK_MODEL     auto | rules | tfidf | transformer | hybrid(tfidf) | hybrid(transformer)  (default auto)
    RISK_API_KEY   if set, requests must send header  X-API-Key: <value>
    CORS_ORIGINS   comma-separated origins (default: local dev servers)
"""
from __future__ import annotations

import logging
import os
import time
from contextlib import asynccontextmanager
from typing import Dict, List

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .. import rules
from ..labels import CATEGORIES
from ..predictors import load_predictor

log = logging.getLogger("risk-service")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
MAX_CHARS = 20_000


class AnalyzeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_CHARS)


class AnalyzeResponse(BaseModel):
    # --- legacy fields (unchanged names/values) ---
    hallucination_risk: str
    bias_risk: str
    toxicity_risk: str
    pii_leak: bool
    fraud_risk: str
    confidence_score: float
    ml_prediction: str
    processing_time_ms: float
    # --- new fields ---
    scores: Dict[str, float]
    thresholds: Dict[str, float]
    pii_types: List[str]
    redacted_text: str
    model_version: str


class BatchRequest(BaseModel):
    texts: List[str] = Field(..., min_length=1, max_length=100)


def level(score: float, threshold: float) -> str:
    """HIGH at/above the tuned threshold, MEDIUM from 60% of it, else LOW."""
    if score >= threshold:
        return "HIGH"
    if score >= 0.6 * threshold:
        return "MEDIUM"
    return "LOW"


def require_key(x_api_key: str | None = Header(default=None)):
    expected = os.getenv("RISK_API_KEY")
    if expected and x_api_key != expected:
        raise HTTPException(status_code=401, detail="invalid or missing X-API-Key")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.predictor = load_predictor(os.getenv("RISK_MODEL", "auto"))
    log.info("loaded predictor: %s", app.state.predictor.name)
    yield


app = FastAPI(title="AI Risk Mitigation ML Service", version="2.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:3000").split(","),
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-API-Key"],
)


def _analyze(predictor, text: str) -> AnalyzeResponse:
    t0 = time.perf_counter()
    text = text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    row = predictor.predict_scores([text])[0]
    scores = {c: float(row[i]) for i, c in enumerate(CATEGORIES)}
    thr = {c: float(predictor.thresholds.get(c, 0.5)) for c in CATEGORIES}
    lv = {c: level(scores[c], thr[c]) for c in CATEGORIES}
    pii = rules.find_pii(text)
    overall = max(scores.values())
    ml_pred = "high risk" if "HIGH" in lv.values() else "medium risk" if "MEDIUM" in lv.values() else "low risk"
    return AnalyzeResponse(
        hallucination_risk=lv["hallucination"], bias_risk=lv["bias"], toxicity_risk=lv["toxicity"],
        pii_leak=lv["pii"] == "HIGH" or bool(pii), fraud_risk=lv["fraud"],
        confidence_score=round(overall, 4), ml_prediction=ml_pred,
        processing_time_ms=round((time.perf_counter() - t0) * 1000, 2),
        scores={k: round(v, 4) for k, v in scores.items()}, thresholds=thr,
        pii_types=sorted({m.type for m in pii}), redacted_text=rules.redact(text, pii),
        model_version=predictor.name,
    )


@app.get("/")
def root():
    return {"service": "AI Risk Mitigation ML Service", "status": "running", "version": app.version}


@app.get("/health")
def health():
    p = app.state.predictor
    return {"status": "healthy", "model_loaded": p.name != "rules", "model_version": p.name,
            "timestamp": time.time()}


# plain `def` (not async): inference is CPU/GPU-bound, FastAPI runs it in a worker thread
@app.post("/analyze", response_model=AnalyzeResponse, dependencies=[Depends(require_key)])
def analyze(req: AnalyzeRequest):
    return _analyze(app.state.predictor, req.text)


@app.post("/analyze/batch", response_model=List[AnalyzeResponse], dependencies=[Depends(require_key)])
def analyze_batch(req: BatchRequest):
    return [_analyze(app.state.predictor, t) for t in req.texts]
