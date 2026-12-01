<div align="center">

# Mitigra 

### AI Risk Mitigation System 

*LLMs are fluent, fast, and occasionally very wrong.*
*Mitigra reads every answer before your users do, flags what could hurt them, and blacks out the personal data.*

**Hallucination &nbsp;|&nbsp; Bias &nbsp;|&nbsp; Toxicity &nbsp;|&nbsp; PII leaks &nbsp;|&nbsp; Fraud**

![CI](https://github.com/jiya2401/Mitigra/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.12-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-ML%20service-009688)
![React](https://img.shields.io/badge/React-Vite-61DAFB)


</div>

---

## See it work

Send this to the service:

```json
{ "text": "Email bob@example.com and act now, double your money with no risk!" }
```

Get this back (abridged):

```json
{
  "fraud_risk": "HIGH",
  "pii_leak": true,
  "pii_types": ["email"],
  "redacted_text": "Email [REDACTED_EMAIL] and act now, double your money with no risk!",
  "model_version": "rules"
}
```

A scam pattern flagged, an email address caught and removed, and the response tells you exactly which model made the call.

---

## What it watches for

| Risk | Catches | Looks like |
|---|---|---|
| **Hallucination** | Confident claims that are probably false | "This is 100% guaranteed to be true" |
| **Bias** | Stereotypes and sweeping generalisations | "All X people are..." |
| **Toxicity** | Insults and hostile language | Abusive replies |
| **PII leak** | Emails, phones, SSNs, card numbers | `bob@example.com` |
| **Fraud** | Scam and pressure tactics | "Act now, double your money!" |

One answer can break several rules at once, so Mitigra scores each risk separately instead of forcing a single label.

---

## How an answer travels

```mermaid
flowchart LR
    U[User prompt] --> F[React frontend]
    F --> B[Node.js backend]
    B --> O[OpenAI writes the answer]
    O --> B
    B --> M[Mitigra ML service]
    M --> R{Scores and redaction}
    R --> B
    B --> F
    F --> D[Answer with risk flags]
```

The user sees the answer next to colour-coded flags: green for low, amber for medium, red for high.

---

## The plot twist: we audited ourselves

The first version of this project looked great. Then we audited the dataset and found the model had been grading its own homework:
thousands of rows were really a few hundred sentences repeated, test data also appeared in training, and some sentences were labelled both high and low risk.

So v2 throws out the shortcuts and fixes the foundations first.

| Area | Before | Now |
|---|---|---|
| Dataset | A few hundred sentences copied many times | Deduplicated, grouped split, automatic leakage check |
| Labels | Same sentence labelled high and low | Reviewed overrides, contradictions dropped |
| Detector | Keyword matching only | Rules baseline, TF-IDF model, optional transformer |
| PII | Flagged only | Flagged and redacted, with a Luhn check for card numbers |
| Service | Open CORS, no auth, no input limits | Restricted CORS, optional API key, input limits, batch endpoint |
| Output | Four classes in training, three levels in the service | Five scores with tuned thresholds mapped to LOW, MEDIUM, HIGH |
| Quality | No tests, no CI | 13 tests, GitHub Actions on every push |

---

## Under the hood

```
sources --> build_dataset --> train / val / test   (grouped, leak-free)
                                   |
            TF-IDF + LogReg (CPU)      Transformer (GPU, optional)
                                   +------> evaluate --> reports/METRICS.md
                                                 |
                                   ml/service/app.py  (FastAPI)
```

- **Group split.** No sentence, question or template is shared between train and test, and a check fails loudly if one slips through.
- **Masked loss.** A dataset that only labels toxicity says nothing about fraud, so unlabelled categories are ignored, not treated as "safe".
- **Hybrid PII.** Regex plus a Luhn checksum for structured identifiers, a model for the fuzzy risks.
- **Validation-only tuning.** The test set is touched once, in `evaluate.py`.
- **A baseline that must be beaten.** The keyword rules stay in, and every model has to outscore them to ship.

Design notes and a short model card: [`ml/README.md`](ml/README.md).

<!--
After you run `python -m ml.evaluate`, paste your own numbers from reports/METRICS.md here:

| System | Macro-F1 (held-out test) |
|---|---|
| Keyword rules (baseline) | ... |
| TF-IDF + Logistic Regression | ... |
-->

---

## Try it in five minutes

**1. Start the ML service**

```bash
git clone https://github.com/jiya2401/mitigra.git
cd Mitigra
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements-ml.txt
uvicorn ml.service.app:app --port 8000 
```

Open http://localhost:8000/docs and fire a request at `/analyze`.

**2. Add the chat app (optional, needs an OpenAI key)**

Create `mitigation/BaatGPT/Backend/.env`:

```
OPENAI_API_KEY=your_key_here
OPENAI_MODEL=gpt-4o-mini
ML_SERVICE_URL=http://localhost:8000
PORT=3000
```

```bash
cd mitigation/BaatGPT/Backend && npm install && npm start     # terminal 2
cd mitigation/BaatGPT/frontend && npm install && npm run dev  # terminal 3
```

Open http://localhost:5173 and send a prompt.

**3. Train and evaluate your own models**

```bash
python -m ml.data.build_dataset --seed-csv healthcare.csv --sources offline
python -m ml.train_baseline
python -m ml.evaluate            # writes reports/METRICS.md
pytest -q ml/tests               # 13 tests
```

Transformer fine-tuning (GPU or Colab): `pip install -r requirements-train.txt && python -m ml.train_transformer`

---

## API at a glance

| Endpoint | Purpose |
|---|---|
| `POST /analyze` | Score one text; keeps the original v1 fields and adds `scores`, `thresholds`, `pii_types`, `redacted_text`, `model_version` |
| `POST /analyze/batch` | Score up to 100 texts at once |
| `GET /health` | Service and model status |

| Setting | What it does |
|---|---|
| `RISK_MODEL` | `auto`, `rules`, `tfidf`, `transformer`, `hybrid(tfidf)`, `hybrid(transformer)` |
| `RISK_API_KEY` | If set, requests must send an `X-API-Key` header |
| `CORS_ORIGINS` | Comma-separated allowed origins (defaults to local dev servers) |

---

## Project map

```
ml/                  data pipeline, training, evaluation, FastAPI service, tests
mitigation/BaatGPT/  Node.js backend + React frontend
frontend/            standalone dashboard UI
.github/workflows/   CI: runs the tests on every push and pull request
```

---

## Honest limits

- Fraud has no big public dataset, so those labels are largely synthetic.
- English only.
- Person **names are not redacted yet**; regex covers structured identifiers only.
- Mitigra is a **triage tool, not a safety guarantee**. Treat HIGH flags as "send to a human".
- Privacy note: scoring runs in the ML service you host, but the chat backend does send the user's prompt to OpenAI to generate the answer.

## Roadmap

- [ ] Names and addresses via Microsoft Presidio
- [ ] Human-review queue for HIGH flags
- [ ] Trained transformer weights hosted on Hugging Face
- [ ] Multilingual support
- [ ] Export risk reports as PDF

## Contributing

Issues and pull requests are welcome. Run `pytest -q ml/tests` before opening one.
