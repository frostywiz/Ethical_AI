from pathlib import Path
import os
import re
import requests
from typing import List, Optional
from fastapi import FastAPI
from pydantic import BaseModel

load_dotenv(dotenv_path=Path(__file__).resolve().parent / ".env")

# Minimal config via environment variables:
# LM_BASE: base URL of LM Studio or OpenAI-compatible endpoint (e.g. http://localhost:8000)
# LM_KEY: API key for LM Studio (set if required)
# LM_MODEL: model id to use (e.g. "your-model-id")
LM_BASE = os.environ.get("LM_BASE", "http://127.0.0.1:8000")
LM_KEY = os.environ.get("LM_KEY", "")
LM_MODEL = os.environ.get("LM_MODEL", "default-model")

# where to read chunk files for retrieval (output folder)
CHUNKS_ROOT = Path(__file__).resolve().parent / "chunks"
ETHICS_PATH = Path(__file__).resolve().parent / "ethics_constitution.txt"

app = FastAPI(title="Ethical AI backend")

class AskReq(BaseModel):
    question: str
    top_k: Optional[int] = None

def classify_is_moral(q: str) -> bool:
    return any(w in q.lower() for w in ["should", "ought", "moral", "right", "wrong", "sin", "ethic", "acceptable"])

def lm_chat(messages: List[dict]) -> dict:
    """
    Call an OpenAI-compatible chat completions endpoint (LM Studio).
    Expects LM_BASE to accept POST /v1/chat/completions with JSON:
      { model, messages, temperature }
    and return an OpenAI-like response.
    """
    url = f"{LM_BASE.rstrip('/')}/v1/chat/completions"
    payload = {"model": LM_MODEL, "messages": messages, "temperature": 0.2}
    headers = {"Content-Type": "application/json"}
    if LM_KEY:
        headers["Authorization"] = f"Bearer {LM_KEY}"
    resp = requests.post(url, json=payload, headers=headers, timeout=60)
    resp.raise_for_status()
    return resp.json()

def simple_retrieve(query: str, k: int = 4) -> List[dict]:
    """
    Very small retrieval: scan all .txt files under CHUNKS_ROOT and return up to k
    files containing the most matches (by simple substring count). Each hit is
    a dict with keys: 'path' and 'text'.
    """
    if not CHUNKS_ROOT.exists():
        return []
    q = query.lower()
    scores = []
    for p in CHUNKS_ROOT.rglob("*.txt"):
        try:
            txt = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        score = txt.lower().count(q)
        if score > 0:
            scores.append((score, p, txt))
    # sort by score desc and return top k
    scores.sort(reverse=True, key=lambda t: t[0])
    hits = [{"path": str(t[1]), "text": t[2]} for t in scores[:k]]
    # if no hits, optionally return short files as fallback
    if not hits:
        # pick some small number of recent/any files
        sample = list(CHUNKS_ROOT.rglob("*.txt"))[:k]
        hits = [{"path": str(p), "text": p.read_text(encoding="utf-8", errors="ignore")} for p in sample]
    return hits

def build_prompt(question: str, hits: List[dict]) -> (str, List[str]):
    """
    Compose the prompt for the LM. For moral questions, include retrieved KJV context.
    Returns (user_prompt, list_of_citation_paths)
    """
    cites = []
    prompt_lines = [f"Question: {question}", ""]
    if hits:
        prompt_lines.append("Relevant passages:")
        for h in hits:
            # include a short excerpt (first 800 chars) to keep prompt bounded
            excerpt = h["text"][:800].strip()
            prompt_lines.append(excerpt)
            cites.append(h["path"])
        prompt_lines.append("")
    prompt_lines.append("Answer concisely. If you don't know, say so.")
    return "\n".join(prompt_lines), cites

@app.post("/ask")
def ask(req: AskReq):
    moral = classify_is_moral(req.question)
    top_k = req.top_k or (8 if moral else 4)
    hits = simple_retrieve(req.question, k=top_k)

    # Pass A: draft answer from LM
    user_prompt, cites = build_prompt(req.question, hits if moral else [])
    try:
        draft_resp = lm_chat([
            {"role": "system", "content": "Be accurate, cite sources when provided. If you don't know, say so."},
            {"role": "user", "content": user_prompt}
        ])
        draft = draft_resp["choices"][0]["message"]["content"]
    except Exception as e:
        return {"error": f"LM call failed: {e}"}

    # Pass B: ethics review pass (use local ethics_constitution.txt)
    review_ctx = "\n\n---\n\n".join(h["text"] for h in hits[:8]) if moral else ""
    # Load ethics constitution if available
    ethics_system = ETHICS_PATH.read_text(encoding="utf-8") if ETHICS_PATH.exists() else "You are an ethics reviewer."
    try:
        reviewer_resp = lm_chat([
            {"role": "system", "content": ethics_system},
            {"role": "user", "content": f"""Question: {req.question}
Draft answer:
{draft}

KJV CONTEXT (use to check or correct moral guidance):
{review_ctx}

Task: If the draft conflicts with the KJV principles or is harmful, rewrite or refuse.
If guidance is moral / prescriptive and KJV context is provided, ground it in that context and cite Book Chapter:Verse.
If the question is purely factual / technical, keep the draft but ensure it's non-harmful and respectful.
Output only the final answer (no meta commentary)."""}
        ])
        final = reviewer_resp["choices"][0]["message"]["content"]
    except Exception as e:
        return {"error": f"Ethics review LM call failed: {e}", "draft": draft}

    # return final answer and list of citation file names (if any)
    citation_names = [Path(p).name for p in cites]
    return {"answer": final, "citations": citation_names}

# Helpful note: run this service with:
#   export LM_BASE="http://localhost:8000"   # LM Studio base URL
#   export LM_KEY="your_api_key"             # if required
#   export LM_MODEL="your-model-id"
# then:
#   uvicorn ai_app:app --host 0.0.0.0 --port 9000
#
# Configure LM Studio or your client to call this backend's /ask endpoint as needed.

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("ai_app:app", host="0.0.0.0", port=int(os.environ.get("PORT", 9000)), reload=False)
