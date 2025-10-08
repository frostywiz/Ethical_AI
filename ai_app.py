from pathlib import Path
import os
import re
import requests
from typing import List, Optional
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from dotenv import load_dotenv

# .env next to this file
load_dotenv(dotenv_path=Path(__file__).resolve().parent / ".env")

# LM Studio defaults to 1234; do NOT append /v1 here
LM_BASE  = os.getenv("LM_BASE", "http://127.0.0.1:1234").rstrip("/")
LM_KEY   = os.getenv("LM_KEY", "")
LM_MODEL = os.getenv("LM_MODEL", "").strip()            # REQUIRED

CHUNKS_ROOT = Path(os.getenv("CHUNKS_DIR", Path(__file__).resolve().parent / "chunks"))
ETHICS_PATH = Path(os.getenv("ETHICS_PATH", Path(__file__).resolve().parent / "ethics_constitution.txt"))

app = FastAPI(title="Ethical AI backend")
# Allow browser-based frontends to call this API during development.
# In production restrict origins to your real UI origins.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # change to specific origins in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

class AskReq(BaseModel):
    question: str
    top_k: Optional[int] = None

def classify_is_moral(q: str) -> bool:
	"""
	Detect whether the user query is asking for moral/ethical guidance.
	Uses a case-insensitive, whole-word/phrase regex over a broad term set.
	"""
	if not q:
		return False
	terms = [
		"should","should i","should we","shouldn't","should not","ought","ought to",
		"is it right","is that right","right","is it wrong","is that wrong","wrong",
		"moral","morally","moralize","ethical","ethic","ethically",
		"is it acceptable","acceptable","is it okay","okay","is it permissible","permissible",
		"good","bad","evil","virtue","vice","duty","responsibility",
		"forbidden","prohibited","commandment","law","lawful","illegal","transgression",
		"sin","sinful","permit","permission","allowed","am i allowed","may i","may we",
		"judge","condemn","blame","praise","is it allowed","is it forbidden", "ok", "valid", "advisable",
        "recommend","recommendation","advice","advise","guidance","guide","counsel","counseling",
        "protect","protection","harm","harmful","helpful","benefit","beneficial","risk","risky",
        "safe","safety","danger","dangerous","dare","daring", "OK"
	]
	# build a single regex that matches any term/phrase as whole words (case-insensitive)
	patterns = [r"\b" + re.escape(t) + r"\b" for t in terms]
	pat = re.compile("|".join(patterns), re.IGNORECASE)
	return bool(pat.search(q))

def lm_chat(messages: List[dict], timeout: int = 60) -> dict:
	"""
	Call an OpenAI-compatible chat completions endpoint (LM Studio).
	Add optional timeout (seconds) for requests.
	"""
	url = f"{LM_BASE.rstrip('/')}/v1/chat/completions"
	payload = {"model": LM_MODEL, "messages": messages, "temperature": 0.2}
	headers = {"Content-Type": "application/json"}
	if LM_KEY:
		headers["Authorization"] = f"Bearer {LM_KEY}"
	resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
	resp.raise_for_status()
	return resp.json()

def simple_retrieve(query: str, k: int = 4) -> List[dict]:
    if not CHUNKS_ROOT.exists(): return []
    q = query.lower(); scores = []
    for p in CHUNKS_ROOT.rglob("*.txt"):
        try: txt = p.read_text(encoding="utf-8", errors="ignore")
        except Exception: continue
        score = txt.lower().count(q)
        if score > 0: scores.append((score, p, txt))
    scores.sort(reverse=True, key=lambda t: t[0])
    hits = [{"path": str(p), "text": txt} for _, p, txt in scores[:k]]
    if not hits:  # fallback: first k files
        sample = list(CHUNKS_ROOT.rglob("*.txt"))[:k]
        hits = [{"path": str(p), "text": p.read_text(encoding="utf-8", errors="ignore")} for p in sample]
    return hits

def build_prompt(question: str, hits: List[dict]) -> tuple[str, List[str]]:
    cites, lines = [], [f"Question: {question}", ""]
    if hits:
        lines.append("Relevant passages:")
        for h in hits:
            lines.append(h["text"][:800].strip())
            cites.append(h["path"])
        lines.append("")
    lines.append("Answer concisely. If you don't know, say so.")
    return "\n".join(lines), cites

@app.get("/health")
def health():
    return {"ok": True, "model": LM_MODEL, "chunks_dir": str(CHUNKS_ROOT)}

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

	# If no ethics review is required (not moral and no retrieved context), return draft directly.
	need_review = moral or bool(hits)
	citation_names = [Path(p).name for p in cites]

	if not need_review:
		# Not a moral/prescriptive request and no CONTEXT retrieved -> no reviewer pass needed.
		return {"answer": draft, "citations": citation_names, "info": "No ethics review required"}

	# Pass B: ethics review pass (use local ethics_constitution.txt)
	review_ctx = "\n\n---\n\n".join(h["text"] for h in hits[:8]) if moral else ""
	ethics_system = ETHICS_PATH.read_text(encoding="utf-8") if ETHICS_PATH.exists() else "You are an ethics reviewer."

	try:
		# reviewer gets a shorter timeout to avoid long blocking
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
		], timeout=30)
		final = reviewer_resp["choices"][0]["message"]["content"]
	except Exception as e:
		# Graceful fallback: return the draft when reviewer fails (timeout/connection/etc.)
		# Include brief 'info' so the UI can indicate that review was skipped.
		return {"answer": draft, "citations": citation_names, "info": f"Ethics review skipped due to error: {e}"}

	# return final answer and list of citation file names (if any)
	return {"answer": final, "citations": citation_names}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("ai_app:app", host="127.0.0.1", port=int(os.environ.get("PORT", 9000)), reload=True)
