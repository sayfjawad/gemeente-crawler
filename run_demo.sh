#!/usr/bin/env bash
set -euo pipefail

URL="${1:-https://www.voorbeeld-gemeente.nl/}"
echo ">>> Using start URL: $URL"

# Check Docker / Qdrant
if ! docker ps >/dev/null 2>&1; then
  echo "Docker is not running. Please start Docker Desktop or Colima."
  exit 1
fi

echo ">>> Ensuring Qdrant is up (docker compose up -d)"
docker compose up -d qdrant

# Python venv
if [ ! -d ".venv" ]; then
  echo ">>> Creating Python venv (.venv)"
  python3 -m venv .venv
fi
source .venv/bin/activate

echo ">>> Installing Python requirements"
pip install -U pip >/dev/null
pip install -r requirements.txt

# Playwright browsers (first time)
python - <<'PY'
try:
    from playwright.sync_api import sync_playwright  # noqa
    print("Playwright is installed.")
except Exception:
    raise SystemExit(1)
PY
if [ $? -ne 0 ]; then
  echo ">>> Installing Playwright browsers (chromium)"
  python -m playwright install chromium
fi

# Ollama models
if ! pgrep -x "ollama" >/dev/null 2>&1; then
  echo ">>> Starting Ollama in background (ollama serve &)"
  (ollama serve >/dev/null 2>&1 &)
  sleep 2
fi
echo ">>> Pulling Ollama models (if not present)"
ollama pull llama3.1:8b || true
ollama pull nomic-embed-text || true

# Crawl
echo ">>> Crawling $URL"
START_URL="$URL" python crawler/crawl_gemeente.py

# Ingest
echo ">>> Ingesting into Qdrant"
python ingest/ingest_qdrant.py

# Start API
echo ">>> Starting API server on http://127.0.0.1:8000"
exec uvicorn api.server:app --host 127.0.0.1 --port 8000
