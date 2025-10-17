from fastapi import FastAPI
from pydantic import BaseModel
from typing import List, Optional
import httpx, os
from qdrant_client import QdrantClient
from qdrant_client.http.models import Filter, FieldCondition, MatchAny
import numpy as np

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "nomic-embed-text")
CHAT_MODEL = os.environ.get("CHAT_MODEL", "llama3.1:8b")
QDRANT_HOST = os.environ.get("QDRANT_HOST", "127.0.0.1")
QDRANT_PORT = int(os.environ.get("QDRANT_PORT", "6333"))
COLLECTION = os.environ.get("QDRANT_COLLECTION", "gemeente_docs")
VECTOR_SIZE = int(os.environ.get("VECTOR_SIZE", "768"))

app = FastAPI(title="Gemeente RAG API", version="0.1.0")

client = QdrantClient(host=QDRANT_HOST, port=QDRANT_PORT)

class AskRequest(BaseModel):
    question: str
    k: int = 6
    site: Optional[str] = None  # restrict to a host if desired

def embed(texts: List[str]) -> np.ndarray:
    # Ollama embeddings API (single prompt per call; we loop)
    vecs = []
    with httpx.Client(timeout=60.0) as http:
        for t in texts:
            r = http.post(f"{OLLAMA_URL}/api/embeddings",
                          json={"model": EMBED_MODEL, "prompt": t})
            r.raise_for_status()
            v = r.json()["embedding"]
            vecs.append(v)
    return np.array(vecs, dtype=np.float32)

def generate_answer(question: str, contexts: List[dict]) -> str:
    # Build a grounded prompt with explicit rules
    sources = []
    ctx_text = []
    for i, c in enumerate(contexts, 1):
        title = c["payload"].get("title","")
        url = c["payload"].get("url","")
        date = c["payload"].get("published_at","")
        snippet = c["payload"].get("text","")[:1200]
        ctx_text.append(f"[{i}] Title: {title}\nURL: {url}\nDate: {date}\nText: {snippet}")
        sources.append(f"[{i}] {title} — {url} ({date})")

    sys = (
        "Je bent een behulpzame assistent voor gemeentelijke informatie. "
        "Antwoord uitsluitend op basis van de context. "
        "Als iets niet in de context staat, zeg dan eerlijk dat het onbekend is. "
        "Geef een kort en feitelijk antwoord in het Nederlands en sluit af met een sectie 'Bronnen' met de genoemde nummers."
    )
    prompt = f"{sys}\n\nContext:\n" + "\n\n".join(ctx_text) + f"\n\nVraag: {question}\nAntwoord:"

    with httpx.Client(timeout=120.0) as http:
        r = http.post(f"{OLLAMA_URL}/api/generate",
                      json={"model": CHAT_MODEL, "prompt": prompt, "stream": False, "options": {"temperature": 0.2}})
        r.raise_for_status()
        ans = r.json().get("response","").strip()

    ans += "\n\nBronnen:\n" + "\n".join(sources)
    return ans

@app.post("/ask")
def ask(req: AskRequest):
    q_vec = embed([req.question])[0].tolist()

    must: List[FieldCondition] = []
    if req.site:
        must.append(FieldCondition(key="site", match=MatchAny(any=[req.site])))

    result = client.search(
        collection_name=COLLECTION,
        query_vector=q_vec,
        limit=req.k,
        query_filter=Filter(must=must) if must else None,
        with_payload=True,
        score_threshold=0.2,
    )
    return {"answer": generate_answer(req.question, result), "hits": len(result)}
