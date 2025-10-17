# Gemeente RAG (macOS, local & offline)

Minimal local setup to **crawl a municipality website**, **ingest** the content into **Qdrant**, and **ask questions** via a tiny FastAPI server that uses **Ollama** locally for both chat and embeddings.

## What you get
- `crawler/crawl_gemeente.py` — polite Playwright crawler (respects robots.txt) that saves clean text to `out/docs.jsonl`.
- `ingest/ingest_qdrant.py` — chunks + embeds (Ollama `nomic-embed-text`) + upserts into Qdrant.
- `api/server.py` — `/ask` endpoint: retrieves from Qdrant and asks Ollama (e.g., `llama3.1:8b`) to answer **with sources**.
- `docker-compose.yml` — Qdrant vector DB.
- Runs **entirely local** on macOS (Apple Silicon or Intel).

## Quick start (2 commands)
1. Start Qdrant:
```bash
docker compose up -d
```
2. Run the demo (pulls Ollama models, installs Python deps, crawls an example URL, ingests, starts API):
```bash
./run_demo.sh https://www.voorbeeld-gemeente.nl/
```
Then call the API:
```bash
curl -s -X POST "http://127.0.0.1:8000/ask" -H "Content-Type: application/json"   -d '{"question":"Wat zijn de parkeertarieven?", "k": 6}'
```

> Replace the URL with your municipality homepage. Be polite and legal: respect robots.txt and fair use.

## Requirements
- **Docker** (or Docker Desktop) running on macOS.
- **Homebrew** recommended: `brew install ollama python@3.11 tesseract`.
- First time Playwright install: `python -m playwright install chromium` (the script will prompt if missing).
- Ollama models:
  - Chat: `ollama pull llama3.1:8b` (or `qwen2.5:7b-instruct`)
  - Embeddings: `ollama pull nomic-embed-text`

## Structure
```
.
├── api/
│   └── server.py
├── crawler/
│   └── crawl_gemeente.py
├── ingest/
│   └── ingest_qdrant.py
├── out/                    # crawler output and (optional) saved PDFs
├── requirements.txt
├── docker-compose.yml
├── run_demo.sh
└── README.md
```

## Notes
- Default embedding model is `nomic-embed-text` (dim=768). If you switch to `bge-m3`, update `VECTOR_SIZE` to 1024.
- The API answers **only** from retrieved context and includes sources (URL + title).
- OCR is enabled only as a fallback (Tesseract). For many PDFs, text extraction is enough.

