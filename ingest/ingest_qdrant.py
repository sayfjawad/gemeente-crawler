import os, json, math, uuid
from typing import List, Dict
from qdrant_client import QdrantClient
from qdrant_client.http.models import Distance, VectorParams, PointStruct
import httpx
import numpy as np

DOCS_PATH = os.path.join("out", "docs.jsonl")
COLLECTION = os.environ.get("QDRANT_COLLECTION", "gemeente_docs")
QDRANT_HOST = os.environ.get("QDRANT_HOST", "127.0.0.1")
QDRANT_PORT = int(os.environ.get("QDRANT_PORT", "6333"))
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "nomic-embed-text")
VECTOR_SIZE = int(os.environ.get("VECTOR_SIZE", "768"))  # nomic-embed-text

client = QdrantClient(host=QDRANT_HOST, port=QDRANT_PORT)

def ensure_collection():
    existing = [c.name for c in client.get_collections().collections]
    if COLLECTION not in existing:
        client.create_collection(
            collection_name=COLLECTION,
            vectors_config=VectorParams(size=VECTOR_SIZE, distance=Distance.COSINE)
        )
        print(f"Created collection '{COLLECTION}' (size={VECTOR_SIZE}, distance=COSINE)")
    else:
        print(f"Collection '{COLLECTION}' exists.")

def chunk(text: str, size_tokens=600, overlap_tokens=60) -> List[str]:
    words = text.split()
    chunks = []
    step = size_tokens - overlap_tokens
    for i in range(0, len(words), step):
        w = words[i:i+size_tokens]
        if len(w) < 100:  # avoid very small tails
            break
        chunks.append(" ".join(w))
    return chunks

def embed(batch: List[str]) -> np.ndarray:
    vecs = []
    with httpx.Client(timeout=60.0) as http:
        for t in batch:
            r = http.post(f"{OLLAMA_URL}/api/embeddings",
                          json={"model": EMBED_MODEL, "prompt": t})
            r.raise_for_status()
            v = r.json()["embedding"]
            vecs.append(v)
    return np.array(vecs, dtype=np.float32)

def load_docs(path: str):
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            try:
                yield json.loads(line)
            except Exception:
                continue

def upsert_points(points: List[PointStruct]):
    if not points:
        return
    client.upsert(collection_name=COLLECTION, points=points)

def main():
    if not os.path.exists(DOCS_PATH):
        raise SystemExit(f"Missing {DOCS_PATH}. Run the crawler first.")
    ensure_collection()

    points: List[PointStruct] = []
    for doc in load_docs(DOCS_PATH):
        base_payload = {
            "url": doc.get("url"),
            "title": doc.get("title"),
            "published_at": doc.get("published_at"),
            "site": doc.get("site"),
        }
        text = doc.get("text", "")
        parts = chunk(text)
        if not parts:
            continue
        vecs = embed(parts)

        url = doc.get("url") or ""
        for j, (chunk_text, vec) in enumerate(zip(parts, vecs)):
            # Use UUIDv5 so ids are valid + stable for the same (url, chunk_idx)
            pid = uuid.uuid5(uuid.NAMESPACE_URL, f"{url}::{j}")
            payload = dict(base_payload)
            payload["text"] = chunk_text
            points.append(PointStruct(id=str(pid), vector=vec.tolist(), payload=payload))

            if len(points) >= 256:
                upsert_points(points); points = []
        print(f"Ingested {len(parts)} chunks from: {doc.get('title','(no title)')}")
    upsert_points(points)
    print("Done.")

if __name__ == "__main__":
    main()
