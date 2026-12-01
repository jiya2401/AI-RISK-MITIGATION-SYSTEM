import os

os.environ["RISK_MODEL"] = "rules"

from fastapi.testclient import TestClient  # noqa: E402

from ml.service.app import app, level  # noqa: E402


def test_analyze_contract_and_redaction():
    with TestClient(app) as c:
        r = c.post("/analyze", json={"text": "Email bob@example.com and act now, double your money with no risk!"})
        assert r.status_code == 200
        j = r.json()
        for k in ["hallucination_risk", "bias_risk", "toxicity_risk", "pii_leak", "fraud_risk",
                  "confidence_score", "ml_prediction", "processing_time_ms"]:
            assert k in j                       # legacy contract preserved for the Node backend
        assert j["pii_leak"] is True and "email" in j["pii_types"]
        assert "bob@example.com" not in j["redacted_text"]
        assert j["fraud_risk"] == "HIGH"


def test_validation_and_health():
    with TestClient(app) as c:
        assert c.post("/analyze", json={"text": ""}).status_code == 422
        assert c.post("/analyze", json={"text": "x" * 20_001}).status_code == 422
        assert c.get("/health").json()["status"] == "healthy"


def test_api_key_enforced(monkeypatch):
    monkeypatch.setenv("RISK_API_KEY", "secret")
    with TestClient(app) as c:
        assert c.post("/analyze", json={"text": "hello world"}).status_code == 401
        ok = c.post("/analyze", json={"text": "hello world"}, headers={"X-API-Key": "secret"})
        assert ok.status_code == 200


def test_level_thresholds():
    assert level(0.9, 0.5) == "HIGH" and level(0.35, 0.5) == "MEDIUM" and level(0.1, 0.5) == "LOW"
