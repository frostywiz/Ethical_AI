import os
import re
from pathlib import Path
import pdfplumber
import tiktoken
from constants import KJV_BOOKS, ALIASES

# ---------- Config ----------
PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = (PROJECT_ROOT / ".").resolve()
OUT_DIR = Path(PROJECT_ROOT / "chunks").resolve()

# token-aware chunking settings (works well for RAG)
TARGET_TOKENS = 450
OVERLAP_TOKENS = 80

_roman_re = re.compile(r'\b[iIvVxXlLcCdDmM]{1,7}\b')
_ord_re = re.compile(r'\b(first|second|third)\b', re.I)

def _normalize(s: str) -> str:
    return re.sub(r'[^a-z0-9 ]', ' ', (s or "").lower()).strip()

def match_book_name(line: str):
    s = (line or "").strip()
    if not s:
        return None
    norm_line = _normalize(s)
    # check aliases first
    for alt, canon in ALIASES.items():
        if alt in norm_line:
            return canon
    # direct normalized match / substring checks
    # require at least 3 chars in the normalized line and only match when
    # the canonical book name appears in the normalized text (avoid empty/short matches)
    for b in KJV_BOOKS:
        bnorm = _normalize(b)
        if bnorm and len(norm_line) >= 3 and bnorm in norm_line:
            return b
    # handle "Book of X" forms (e.g. "The First Book of Moses called Genesis")
    m = re.search(r'\b(?:the\s+)?book\s+of\s+([a-z0-9 ]{3,60})\b', norm_line)
    if m:
        name = m.group(1).strip()
        for b in KJV_BOOKS:
            if _normalize(name) in _normalize(b) or _normalize(b) in _normalize(name):
                return b
    # numeric-prefixed books (1/2/3 Samuel, Corinthians, Thessalonians, etc.)
    for b in KJV_BOOKS:
        if b and b[0].isdigit():
            parts = b.split(" ", 1)
            if len(parts) != 2:
                continue
            arabic, base = parts[0], parts[1]
            base_norm = _normalize(base)
            if base_norm and base_norm in norm_line:
                # look for a numeral indicator in the line (arabic, roman, or ordinal)
                if re.search(rf'\b{arabic}\b', norm_line) or _roman_re.search(s) or _ord_re.search(s):
                    return b
    return None

BOOK_PAT = re.compile(rf"^({'|'.join(re.escape(b) for b in KJV_BOOKS)})\b", re.IGNORECASE)
CHAPTER_PAT = re.compile(r"^\s*(Chapter|CHAPTER)\s+([IVXLCDM\d]+)\b")
# Accept forms like "{1:1} ...", "1:1 ...", "1.1 ...", or simple "1 ..." (verse-only)
VERSE_PAT = re.compile(r"^\s*(?:\{)?(?:(\d{1,3})[:\.](\d{1,3})|(\d{1,3}))(?:\})?\s*(.+)$")

enc = tiktoken.get_encoding("cl100k_base")
def count_tokens(text: str) -> int:
    tokens = enc.encode(text)
    return len(tokens)

def ensure_dir(path: Path):
    path.mkdir(parents=True, exist_ok=True)
    
def roman_to_int(s: str) -> int | None:
    try:
        return int(s)
    except ValueError:
        roman_map = {'M':1000,'D':500,'C':100,'L':50,'X':10,'V':5,'I':1}
        total, prev = 0, 0
        for c in s.upper():
            val = roman_map.get(c,0)
            total += val - 2*prev if val>prev else val
            prev = val
        return total if total > 0 else None
    except Exception as e:
        print(f"Could not convert {s} to int: {e}")
        pass
    
def extract_text_from_pdf(pdf_path: Path) -> list[str]:
     # Try PyMuPDF (fitz) first
    try:
        import fitz  # PyMuPDF
        lines = []
        with fitz.open(pdf_path) as doc:
            for page in doc:
                blocks = page.get_text("blocks")  # (x0,y0,x1,y1, text, block_no, ...)
                # sort by column (x0) then by y
                blocks.sort(key=lambda b: (int(b[0] // (page.rect.width/2)), b[1], b[0]))
                for b in blocks:
                    txt = (b[4] or "").strip()
                    if txt:
                        lines.extend([ln.rstrip() for ln in txt.splitlines()])
        return lines
    except Exception:
        pass
    
    lines = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            t = page.extract_text() or ""
            t = t.replace("\u00ad", "")  # soft hyphen
            lines.extend([ln.rstrip() for ln in t.splitlines()])
    return lines

def write_text_to_file(path: Path, content: str):
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)