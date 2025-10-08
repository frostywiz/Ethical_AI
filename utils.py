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

    # 1) aliases: require whole-word match of alias in normalized line
    for alt, canon in ALIASES.items():
        if re.search(rf'\b{re.escape(alt)}\b', norm_line):
            return canon

    # 2) clear heading matches: exact equality or starts-with canonical book name
    for b in KJV_BOOKS:
        bnorm = _normalize(b)
        if not bnorm:
            continue
        if norm_line == bnorm or norm_line.startswith(bnorm + " "):
            return b

    # 3) numeric-prefixed books (1/2/3 Samuel, Corinthians, John epistles, etc.)
    #    match only when the numeral/ordinal/roman corresponds to this specific book
    ord_map = {'first':'1','second':'2','third':'3'}
    for b in KJV_BOOKS:
        if b and b[0].isdigit():
            parts = b.split(" ", 1)
            if len(parts) != 2:
                continue
            arabic, base = parts[0], parts[1]
            base_norm = _normalize(base)
            if base_norm and re.search(rf'\b{re.escape(base_norm)}\b', norm_line):
                # 3a: arabic (e.g., "1 John")
                if re.search(rf'\b{arabic}\b', norm_line):
                    return b
                # 3b: roman numerals (I, II, III) — convert and compare
                m_roman = _roman_re.search(s)
                if m_roman:
                    try:
                        from __main__ import roman_to_int as _rt  # try to reuse if present; fallback defined later
                        rint = _rt(m_roman.group(0))
                    except Exception:
                        from utils import roman_to_int as _rt2
                        rint = _rt2(m_roman.group(0))
                    if rint and str(rint) == arabic:
                        return b
                # 3c: ordinal words ("first","second","third")
                m_ord = re.search(r'\b(first|second|third)\b', norm_line, re.I)
                if m_ord:
                    if ord_map.get(m_ord.group(1).lower()) == arabic:
                        return b

    # 4) explicit "First/Second/Third Epistle of ..." patterns (covers "Second Epistle of John", etc.)
    m_ep = re.search(r'\b(first|second|third|1|2|3)\b[^a-z0-9]{0,8}epistl', norm_line)
    if m_ep:
        num_word = m_ep.group(1).lower()
        num = {'first':'1','second':'2','third':'3','1':'1','2':'2','3':'3'}.get(num_word)
        if num:
            for b in KJV_BOOKS:
                if b.startswith(num + " "):
                    base_norm = _normalize(b.split(" ",1)[1])
                    if re.search(rf'\b{re.escape(base_norm)}\b', norm_line):
                        return b

    # 5) "Book of X" forms (e.g. "The First Book of Moses, called Genesis")
    m = re.search(r'\b(?:the\s+)?book\s+of\s+([a-z0-9 ]{3,80})\b', norm_line)
    if m:
        name = m.group(1).strip()
        for b in KJV_BOOKS:
            if re.search(rf'\b{re.escape(_normalize(name))}\b', _normalize(b)) or re.search(rf'\b{re.escape(_normalize(b))}\b', _normalize(name)):
                return b

    # 6) conservative short-line fallback: require most tokens of the line to match the book tokens
    if len(s) <= 60:
        connectors = {"the","of","and","book","song","songs","called","first","second","third"}
        tokens = [t for t in norm_line.split() if t]
        if not tokens:
            return None
        for b in KJV_BOOKS:
            btokens = _normalize(b).split()
            if not btokens:
                continue
            non_connectors = [t for t in tokens if t not in connectors]
            if non_connectors and all(t in btokens for t in non_connectors) and len(tokens) <= len(btokens) + 2:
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