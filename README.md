# FinSight — Agentic Financial Research & SEC Filing Intelligence

**Live Deployed Application:** [https://finsight-api-xbw1.onrender.com](https://finsight-api-xbw1.onrender.com)  
**Interactive Swagger API Docs:** [https://finsight-api-xbw1.onrender.com/docs](https://finsight-api-xbw1.onrender.com/docs)

FinSight is a full-stack AI financial research application that answers qualitative and quantitative questions over SEC Form 10-K filings and live **SEC EDGAR XBRL** disclosures. It combines **PostgreSQL (`pgvector`)** semantic retrieval, **LangChain** document chunking, a **LangGraph** conditional workflow, **deterministic Python financial calculators**, **AWS S3 (`boto3`)** raw filing archival, and **Google Gemini** for grounded answer synthesis with page-level citations.

> **Disclaimer:** Educational portfolio prototype only — not investment or financial advice. Always verify generated outputs against official SEC filings.

## Key Features
- **Grounded SEC 10-K RAG Pipeline:** Extracts page/section metadata (`pypdf`), chunks via `RecursiveCharacterTextSplitter`, embeds locally into 384-d vectors (`fastembed` ONNX `BAAI/bge-small-en-v1.5`), and searches via cosine similarity in **Supabase PostgreSQL (`pgvector`)**.
- **Live SEC EDGAR API Ingestion (`POST /ingest/edgar`):** Dynamically resolves any U.S. stock ticker (e.g., `NVDA`, `TSLA`, `AMZN`, `GOOGL`) to its 10-digit SEC CIK, pulls audited multi-year XBRL financials (`Revenues`, `OperatingIncomeLoss`, `NetIncomeLoss`) and 10-K metadata from `data.sec.gov`, archives raw artifacts to **AWS S3 (`boto3`)** (with automatic zero-cost local fallback), and indexes vectors on the fly.
- **LangGraph Conditional Routing (`graph.py`):** Routes queries between qualitative vector RAG (`rag_node`) and deterministic Python financial arithmetic (`calculator_node` in `tools.py`) with a strict `recursion_limit=4` so the LLM never performs mental math.
- **Hallucination & Prompt-Injection Guardrails:** Enforces a minimum cosine similarity threshold (`0.42`), treats filing text as untrusted data, and explicitly refuses to answer when evidence is absent.

## Architecture
1. **Frontend (`frontend/index.html`):** Responsive Tailwind UI with live SEC EDGAR ticker ingestion, company filter, route badges (`RAG` vs `Deterministic Calculator`), and source citation cards.
2. **FastAPI Backend (`backend/app/main.py`):** Serves `GET /health`, `GET /documents`, `POST /ingest/edgar`, and `POST /ask` with Pydantic validation.
3. **Storage Layer (`backend/app/db.py`, `aws_storage.py`):** Supabase PostgreSQL + `pgvector` for embeddings and AWS S3 (`boto3`) for raw filing archival.

## Local Setup & Evaluation
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt
cp .env.example .env  # Add GEMINI_API_KEY, DATABASE_URL, and optional AWS_S3_BUCKET
PYTHONPATH=backend python backend/app/ingest.py
PYTHONPATH=backend python backend/tests/eval_suite.py
uvicorn app.main:app --app-dir backend --reload --port 8000
```

## Free-Tier Constraints & Limitations
- Hosted on Render Free Tier (512 MB RAM; spins down after 15 minutes of inactivity, causing a ~50s cold-start on first visit) and Supabase Free Tier (pauses after 7 days of inactivity).
- Google AI Studio Free Tier (`gemini-3.5-flash-lite`) is subject to RPM/RPD rate limits (~5–15 requests per minute); running the 12-case evaluation suite rapidly may occasionally hit a 429 rate limit if executed back-to-back.
