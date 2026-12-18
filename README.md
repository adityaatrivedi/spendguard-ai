---
title: SpendGuard AI
emoji: 🛡️
colorFrom: indigo
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
---

# SpendGuard AI

**SpendGuard AI** is a production-grade **Autonomous Expense Audit & Policy-Enforcement Microservice** built for Indian B2B2C corporate spend management platforms (handling GST invoices, employee reimbursements, and corporate card claims).

> **Preparing for a technical interview?** Read the complete zero-to-one engineering walkthrough and interview defense guide in [INTERVIEW_PREP.md](INTERVIEW_PREP.md).

---

## Key Capabilities
- **FastAPI REST API (`app/main.py`)**: Pydantic v2 validation (`extra="forbid"` strict response schema), `X-Idempotency-Key` replay & conflict detection (`409`), JSON and `multipart/form-data` receipt upload, and structured JSON logging.
- **Pre-LLM PII Redaction (`app/privacy.py`)**: Deterministic regex + Luhn card check + contextual spaCy NER masking `[CARD_REDACTED]`, `[PAN_REDACTED]`, `[AADHAAR_REDACTED]`, `[PHONE_REDACTED]`, `[EMAIL_REDACTED]`, and `[NAME_REDACTED]` **before** external LLM inference while preserving 15-char Indian GSTINs, merchant names, dates, and line items.
- **Adversarial Prompt-Injection Defense (`app/security.py`, `app/extractor.py`)**: Scans receipt text and inspects `PyMuPDF` span metadata for concealed white-on-white or microscopic PDF text layers, neutralizes XML tag breakouts, wraps untrusted content in `<untrusted_receipt_data>`, and flags `PROMPT_INJECTION_DETECTED`.
- **FinOps Tiered Model Router (`app/router.py`)**:
  - `TIER_1_FAST`: OCR/PDF parsing + lightweight structured extraction for clean digital receipts.
  - `TIER_2_MULTIMODAL`: Escalates only when confidence `< 0.85`, itemized breakdown is missing, claim amount `> ₹5,000`, or a policy/security anomaly triggers.
  - Logs `routing_tier`, `latency_ms`, `input_tokens`, `output_tokens`, `estimated_cost_inr`, and `cost_saved_vs_all_tier2_inr` to SQLite.
- **Model Context Protocol Server (`app/mcp_server.py`)**: Official `mcp` SDK (`MCPServer` + `mcp.Client`) exposing three auditable, read-only tools:
  1. `get_employee_policy(employee_role, city_tier, category)`
  2. `check_duplicate_claim(employee_id, merchant_gstin, amount, invoice_date)` (exact + fuzzy near-duplicate within 7 days)
  3. `validate_line_items(items)` (alcohol, tobacco, personal wellness/entertainment with safe-phrase word-boundary guards)
- **Automated Benchmark (`evals/`) & Test Suite (`tests/`)**: 25 synthetic PNG/PDF receipts (`evals/generate_samples.py` + `evals/run_evals.py`) and comprehensive `pytest` suite (`tests/test_audit_pipeline.py`).
- **Enterprise Web Console (`frontend/` served at `/`)**: Crisp FinTech UI served directly by FastAPI with 1-click scenarios (`Clean GST Bill`, `Hidden Alcohol + Card PII`, `Duplicate Claim`, `White-Text PDF Attack`), drag-and-drop receipt uploader, `X-Idempotency-Key` replay tester, step-by-step audit trace tabs, FinOps SVG charts, and searchable Claims Ledger (plus optional Streamlit fallback in `ui/app.py`).

---

## Project Layout

```text
.
├── app/
│   ├── __init__.py
│   ├── config.py          # Pydantic settings & FinOps INR pricing constants
│   ├── schemas.py         # Strict Pydantic v2 API & trace models
│   ├── database.py        # SQLite WAL schema & connection helpers
│   ├── extractor.py       # PyMuPDF span analysis, Tesseract OCR & visual PII redactor
│   ├── privacy.py         # Pre-LLM Indian PII redaction (GSTIN-safe)
│   ├── security.py        # Prompt-injection & white-text defense + XML isolation
│   ├── mcp_server.py      # Official MCP SDK server (3 read-only policy/audit tools)
│   ├── router.py          # Tier 1 / Tier 2 FinOps router & INR telemetry tracker
│   ├── agent.py           # End-to-end audit pipeline orchestrator
│   └── main.py            # FastAPI REST endpoints & structured JSON logging
├── data/
│   ├── seed.py            # Seeds 36 Indian spend policies & 10 historical claims
│   └── spendguard.db      # Seeded SQLite database
├── evals/
│   ├── generate_samples.py # Generates 25 synthetic receipt PNGs & PDFs
│   └── run_evals.py        # Benchmarks extraction, P/R/F1, p95 latency & FinOps savings
├── frontend/
│   ├── index.html          # Enterprise web console served at GET /
│   ├── styles.css          # FinTech UI design system
│   └── app.js              # Interactive workbench, trace tabs & SVG FinOps charts
├── ui/
│   └── app.py              # Optional Streamlit demo & FinOps dashboard
├── tests/
│   └── test_audit_pipeline.py # Comprehensive pytest suite
├── INTERVIEW_PREP.md      # Zero-to-one engineering & interview preparation guide
├── pyproject.toml
├── Dockerfile
├── .dockerignore
├── requirements.txt
├── requirements-prod.txt
└── .env.example
```

---

## Quickstart

### 1. Setup Environment & Seed Database
```bash
uv venv --system-site-packages .venv
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/python data/seed.py --reset
```
*(Optional: copy `.env.example` to `.env` and add `GEMINI_API_KEY` or `OPENAI_API_KEY`; without external keys, `SPENDGUARD_LLM_MODE=auto` cleanly runs the deterministic local OCR/NLP engine.)*

### 2. Run the Web Console & API Server (Single Command)
```bash
.venv/bin/uvicorn app.main:app --reload --port 8000
```
- **Web Console**: `http://localhost:8000`
- **API Docs (Swagger)**: `http://localhost:8000/docs`

*(Optional Streamlit fallback if needed: `.venv/bin/python -m streamlit run ui/app.py`)*

### 3. Run Automated Tests & 25-Sample Benchmark
```bash
# Run pytest suite
.venv/bin/pytest -v tests/test_audit_pipeline.py

# Generate 25 synthetic receipts & run benchmark
.venv/bin/python evals/generate_samples.py
.venv/bin/python evals/run_evals.py
```

### 4. Deploy Free on Hugging Face Spaces (Docker SDK)
1. Create a new **Space** on Hugging Face selecting **Docker** as the SDK.
2. Push this repository to your Space remote (or connect via GitHub sync):
   ```bash
   git remote add hf https://huggingface.co/spaces/<your-hf-username>/spendguard-ai
   git push hf main
   ```
3. In your Space **Settings → Variables and secrets**, add:
   - **Secret**: `GEMINI_API_KEY` (or `OPENAI_API_KEY`)
   - **Variables**: `SPENDGUARD_LLM_MODE=gemini`, `SPENDGUARD_TIER1_MODEL=gemini-3.5-flash-lite`, `SPENDGUARD_TIER2_MODEL=gemini-3.8-flash`
4. Open your standalone live app at `https://<your-hf-username>-spendguard-ai.hf.space`.

### 5. Verified Benchmark Snapshot (`evals/run_evals.py` & `pytest`)
- **Pytest (`tests/test_audit_pipeline.py`)**: `15 passed` (idempotency replay & `409` conflict, Pydantic `422` validation, PII masking + GSTIN & visual year preservation, white-text PDF prompt-injection & metadata tampering blocking, 7-day duplicate/near-duplicate & cross-employee detection, Tier 1 -> Tier 2 escalation, MCP tool calls, `GST_MATH_DISCREPANCY`, multipart image OCR, HITL review & policies API, and web console serving).
- **25-Sample Benchmark**:
  - **Extraction Accuracy**: `100.00%` (`merchant_name`, `gstin`, `invoice_date`, `total_amount`, `tax_amount`, `line_items`)
  - **Decision & Routing Accuracy**: `100.00%` (`Tier 1 = 11`, `Tier 2 = 14`)
  - **Violation & Security Detection**: `Precision = 1.0000`, `Recall = 1.0000`, `F1 = 1.0000` (`TP=18, FP=0, FN=0`)
  - **PII Redaction Recall / GSTIN Preservation**: `100.00%` / `100.00%`
  - **Latency**: `Mean = 157.80 ms`, `p50 = 80.00 ms`, `p95 = 281.60 ms`
  - **FinOps Cost Savings**: `₹2.0231` total cost vs. `₹3.5050` all-Tier-2 (`₹1.4819` / `42.28%` saved)
