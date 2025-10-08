# Ethical_AI

Small toolset to extract and chunk KJV (and other) PDFs for retrieval-augmented generation, plus a simple FastAPI backend that drafts answers and runs an ethics-review LM pass.

Quick overview
- main.py — scan a folder of PDFs and produce token-aware text chunks (KJV-aware parsing for the King James Bible).
- make_chunks.py / utils.py — PDF text extraction, KJV-aware book/chapter/verse parsing and chunking logic.
- ai_app.py — FastAPI service that calls an OpenAI-compatible LM (LM Studio) for a draft pass and an ethics-review pass.
- ethics_constitution.txt — hidden system prompt used for ethics review (KJV opt-in behavior).
- chunks/ — output folder with per-PDF chunk files and debug reports (_parse_report.txt, _parsed_books.txt, _toc_parsed.txt, _book_hits_accepted.txt, ...).

Prerequisites
- Python 3.9+ (3.10/3.11 recommended)
- pip install dependencies:
```bash
  pip install -r requirements.txt
```

**Note: `fitz` (PyMuPDF) is optional; pdfplumber is used as fallback.**

Setup (local)
1. Create and activate venv
   - Windows (PowerShell):
     .\.venv\Scripts\Activate.ps1
   - Windows (cmd):
     .\.venv\Scripts\activate.bat
   - macOS / Linux:
     python -m venv .venv && source .venv/bin/activate
2. Install deps:
   pip install -r requirements.txt
   (or individually: fastapi uvicorn requests pdfplumber tiktoken pymupdf)
3. Create .env file with the following data:
```bash
    LM_BASE=http://127.0.0.1:1234
LM_MODEL=llama-3-8b-instruct   # or whatever name LM Studio shows for your model
LM_KEY=                        # leave empty if using LM studio. Otherwise leaev empty unless you configured an API key

# Paths (override if needed)
# Specify what directory to store/load text chunks
CHUNKS_DIR=<route to the chunks you want to use>
ETHICS_PATH=<route to your constitution>
```

Running the PDF chunker
- Single PDF:
  python main.py --src "C:\path\to\The-Holy-Bible-King-James-Version.pdf" --out "./chunks"
- Directory (recursively finds PDFs):
  python main.py --src "c:\Users\caleb\.vscode\Ethical_AI" --out "./chunks"
- Output per PDF is written to: chunks/<relative-path>/<pdf-stem>/
  Important debug files:
  - _parse_report.txt — counts (books/chapters/verses)
  - _parsed_books.txt — canonical book keys found
  - _toc_parsed.txt — TOC -> canonical book mapping
  - _book_hits_accepted.txt / _book_hits_skipped.txt — which lines were treated as headings

Running the LM backend (ai_app.py)
1. Set env vars:
   export LM_BASE="http://127.0.0.1:8000"
   export LM_KEY="..."            # optional
   export LM_MODEL="your-model-id"
2. Start service:
   uvicorn ai_app:app --host 0.0.0.0 --port 9000
3. POST to /ask with JSON:
   { "question": "Is it right to ... ?", "top_k": 8 }

Behavior notes
- KJV handling is opt-in: the ethics reviewer will only include KJV quotes when the user explicitly requests scripture-based guidance (ethics_constitution.txt controls this).
- If the KJV parser fails or finds very few verses the chunker falls back to generic token chunking.
- If a run produces wrong mappings, check the debug files in the PDF output folder and paste a few lines from extract_text_from_pdf for tuning.

Troubleshooting
- Many false matches? Delete the output folder for that PDF and re-run after tweaking utils.match_book_name.
- LM calls failing? Confirm LM_BASE and LM_MODEL, and test the LM Studio chat endpoint independently.
- Missing chunks? Check _parse_report.txt; if a fallback occurred you’ll find FALLBACK=GENERIC noted.

Next steps / ideas
- Add a requirements.txt (freeze your working environment).
- Replace simple retrieval with vector DB (FAISS) for better RAG.
- Add authentication for ai_app / rate limiting for production.

License & notes
- Tooling is a local utility; handle KJV text per public-domain licensing. No external scraping inside the codebase.