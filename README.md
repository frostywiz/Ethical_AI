
# Ethical_AI

A small toolkit to:
- **chunk** the KJV (and other PDFs) for retrieval-augmented generation (RAG),
- run a **FastAPI** backend that drafts answers and then applies a **hidden KJV ethics-review** pass,
- use **LM Studio** as the local, OpenAI-compatible model server.

> LM Studio exposes OpenAI-compatible endpoints like `/v1/models`, `/v1/chat/completions`, `/v1/embeddings`. You can point standard OpenAI clients at its base URL.

---

## Repo layout

- `main.py` – scans folders of PDFs and produces token-aware text chunks (KJV-aware parser included).
- `make_chunks.py`, `utils.py` – PDF extraction & chunking helpers.
- `ai_app.py` – FastAPI service:
  1) retrieve top-k chunks,
  2) call LM Studio for a **draft**,
  3) call LM Studio again as a **KJV reviewer** using `ethics_constitution.txt`.
- `ethics_constitution.txt` – hidden system prompt (server-side only).
- `frontend/index.html` – minimal UI that calls `POST /ask`.
- `chunks/` – output per-PDF chunk files (+ debug files like `_parse_report.txt`).

---

## Prerequisites

- **Python 3.10+** (3.11 recommended)  
- **LM Studio** desktop app (Windows/Mac/Linux): download & install from https://lmstudio.ai/download

### Python deps

```bash
pip install -r requirements.txt
```

---

## Create chunks (once per corpus update)

**Single PDF**
```bash
python main.py --src "C:\path\to\The-Holy-Bible-King-James-Version.pdf" --out ".\chunks"
```

**Recursive directory**
```bash
python main.py --src "C:\Users\<you>\.vscode\Ethical_AI" --out ".\chunks"
```

Outputs land under:
```
chunks/<Religion>/<Work>/*.txt
```

Useful debug:
- `_parse_report.txt` – counts (books/chapters/verses; notes `FALLBACK=GENERIC` if triggered)
- `_parsed_books.txt`, `_toc_parsed.txt`, `_book_hits_*` – header detection reports

---

## Configure the backend

Create **.env** next to `ai_app.py`:

```ini
# LM Studio base URL (no /v1 here)
LM_BASE=http://127.0.0.1:1234

# Model ID: must match GET /v1/models exactly (e.g., meta-llama-3-8b-instruct)
LM_MODEL=meta-llama-3-8b-instruct
LM_KEY=        # usually blank for LM Studio

# Paths
CHUNKS_DIR=C:\Corpora\KJV
ETHICS_PATH=C:\Users\<you>\.vscode\Ethical_AI\ethics_constitution.txt

# (optional) runtime tuning
LM_TIMEOUT=180
LM_MAX_TOKENS=256
REVIEW_NON_MORAL=false
```

Verify the model ID:
```bash
curl http://127.0.0.1:1234/v1/models
```
(Use the exact `id` shown in the response.)

---

## Boot sequence (local)

### 1) Start LM Studio’s Local Server
- Open LM Studio → **Developer → Local Server** → select your model (e.g., `meta-llama-3-8b-instruct`) → **Start Server**.
- Quick check:
  ```bash
  curl http://127.0.0.1:1234/v1/models
  ```

### 2) Run the backend (FastAPI)
```bash
uvicorn ai_app:app --reload --port 9000
```
- Health: http://127.0.0.1:9000/health  
- API docs: http://127.0.0.1:9000/docs  (FastAPI serves interactive docs at `/docs`.)

### 3) Run the frontend
Serve `frontend/`:
```bash
cd frontend
python -m http.server 5500
# open http://127.0.0.1:5500
```
**Or** mount the static frontend in FastAPI (same-origin, no CORS):

```python
# in ai_app.py, after `app = FastAPI(...)`
from fastapi.staticfiles import StaticFiles
from pathlib import Path
app.mount("/", StaticFiles(directory=str(Path(__file__).parent / "frontend"), html=True), name="static")
```
Then open: http://127.0.0.1:9000/

---

## Using the API

**POST /ask**
```bash
curl -s http://127.0.0.1:9000/ask   -H "Content-Type: application/json"   -d "{"question":"What does the KJV teach about forgiveness?","top_k":8}"
```

Response includes:
- `answer` – final reviewer output
- `citations` – chunk filenames used

---

## Notes on retrieval (upgrade when ready)

For better semantic retrieval than substring counts:
- Use **sentence-transformers `all-MiniLM-L6-v2`** (384‑dim embeddings): https://www.sbert.net/docs/pretrained_models.html#sentence-embedding-models
- Build a FAISS index; normalize vectors and use **`IndexFlatIP`** (inner product ≈ cosine on normalized vectors): https://github.com/facebookresearch/faiss/wiki/Faiss-indexes#flat

---

## Troubleshooting

- **“Not Found” at /** → use `/health` or `/docs`; add a root route if desired.
- **`model not found`** → `.env` `LM_MODEL` must match `/v1/models`.
- **Reviewer timeout** → raise `LM_TIMEOUT` (e.g., 300), reduce `LM_MAX_TOKENS`, trim/reduce context per hit.
- **VS Code sluggish with many files** → exclude `chunks/` in workspace settings.

---

## Security

- Keep LM Studio **local/LAN only**; do not expose it to the public internet.
- If deploying FastAPI publicly, put HTTPS + auth in front (e.g., reverse proxy).

---

## Roadmap

- Swap substring retrieval with **embeddings + FAISS** for better recall/precision.
- Add auth/rate-limiting on `/ask`.
- Extend corpus to other religions in separate folders.
