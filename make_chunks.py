from utils import BOOK_PAT, CHAPTER_PAT, VERSE_PAT, DATA_DIR, OUT_DIR, TARGET_TOKENS, OVERLAP_TOKENS, roman_to_int, ensure_dir, extract_text_from_pdf, count_tokens, write_text_to_file, match_book_name
import re
from constants import KJV_BOOKS
from pathlib import Path
import time
import os

# Looser matchers for PDFs with odd formatting
BOOK_ANY_PAT = re.compile(rf"\b({'|'.join(re.escape(b) for b in KJV_BOOKS)})\b", re.IGNORECASE)
CHAPTER_PAT_2 = re.compile(r"^\s*(CHAP\.?|Chap\.?|CHAPTER|Chapter)\s*([IVXLCDM\d]+)\b")
def chunk_kjv(pdf_path: Path, dst_dir: Path):
    """
    KJV-aware parsing: Book -> Chapter -> Verse, then token-aware chunks with overlap.
    """
    ensure_dir(dst_dir)
    t_start_run = time.perf_counter()
    lines = extract_text_from_pdf(pdf_path)

    data: dict[str, dict[int, list[tuple[int, str]]]] = {}
    current_book: str | None = None
    current_chapter: int | None = None
    accepted_book_hits: list[tuple[str,str]] = []
    skipped_book_hits: list[tuple[str,str]] = []
    # TOC parsing state
    in_toc = False
    toc_parsed: list[tuple[str,str]] = []
    TOC_SKIP = {"preface", "old testament", "new testament", "table of contents"}
    toc_line_re = re.compile(r'^\s*([A-Za-z0-9 ,\'’\-&]+?)\s*(?:\.+|\s{2,})\s*\d+\s*$', re.UNICODE)

    def ensure_book(b: str):
        if b not in data:
            data[b] = {}

    # helper to filter out table-of-contents, headers/footers and other noise
    NOISE_PAT = re.compile(r"(Downloaded from|Table of Contents|Page\b|www\.|http:|https:|\.{3,})", re.IGNORECASE)

    for raw in lines:
        s = raw.strip()
        if not s:
            continue
        # skip obvious noise (TOC entries, headers with 'Page', URLs, or ellipses)
        if NOISE_PAT.search(s):
            continue
        # detect start of TOC and parse entries like "Genesis ... 1"
        low = s.lower()
        if low.startswith("table of contents"):
            in_toc = True
            continue
        if in_toc:
            # stop TOC parsing if we hit a clear section break
            if low in ("", "preface", "preface to pdf version", "preface to 1611 translation"):
                continue
            if low in ("old testament", "new testament"):
                # keep parsing, but skip these headings
                continue
            m_toc = toc_line_re.match(s)
            if m_toc:
                name_raw = m_toc.group(1).strip()
                nlow = name_raw.lower()
                if nlow in TOC_SKIP:
                    continue
                # map TOC name to canonical book
                book_hit_toc = match_book_name(name_raw)
                if book_hit_toc:
                    # ensure book exists in data (do not set current_chapter yet)
                    ensure_book(book_hit_toc)
                    toc_parsed.append((name_raw, book_hit_toc))
                    # continue parsing TOC lines
                    continue
            # if line does not match TOC pattern and is fairly long, assume TOC ended
            if len(s) > 120 or re.search(r'[A-Za-z]{2,}\s+\.\s+[A-Za-z]{2,}', s) is None:
                # end TOC parsing after a few non-matches; flip off if we see "New Testament" or start of content
                # we'll keep in_toc until explicit end detected; here, simple heuristic:
                # if we've parsed any TOC entries, stop when encountering a non-TOC-looking line
                if toc_parsed:
                    in_toc = False
            # continue main loop so we don't treat TOC lines as headings again
            continue
        # match book name either at line start or anywhere in the line (TOC or headers)
        book_hit = match_book_name(s)
        if book_hit:
            # heuristics to avoid treating TOC-like lines as real headings
            # consider a line TOC-like if it ends with a page number, contains multiple dots, or is long with a trailing digit
            toc_like = bool(re.search(r'\.{2,}', s)) or bool(re.search(r'\b\d{1,4}\s*$', s))
            starts_with_book = bool(re.match(rf"^\s*{re.escape(book_hit)}\b", s, re.I))
            is_all_caps = s.isupper()
            looks_like_heading = starts_with_book or is_all_caps or (not re.search(r'\d', s) and len(s) < 80)
            if toc_like and not looks_like_heading:
                skipped_book_hits.append((s, book_hit))
                # do not set current_book on TOC-like lines
                continue
            # accept as a real heading
            accepted_book_hits.append((s, book_hit))
            current_book = book_hit
            ensure_book(current_book)
            current_chapter = None
            continue
        # some PDFs put a bare book heading in ALL CAPS without the exact book token;
        # accept short all-caps lines as a book heading if we can map them
        if not current_book and len(s) < 40 and s.isupper():
            book_hit = match_book_name(s.title())
            if book_hit:
                current_book = book_hit
                ensure_book(current_book)
                current_chapter = None
                continue
        # accept multiple chapter header formats
        m_ch = CHAPTER_PAT.match(s) or CHAPTER_PAT_2.match(s)
        if m_ch and current_book:
            ch_label = m_ch.group(2)
            ch_num = roman_to_int(ch_label)
            if ch_num:
                data[current_book].setdefault(ch_num, [])
                current_chapter = ch_num
            continue
        # Some PDFs do not include the word 'Chapter' — chapters may appear as a single number line
        # treat lines that are just a number as chapter markers when we're inside a book
        if current_book and re.fullmatch(r"\d{1,3}", s):
            ch_num = int(s)
            data[current_book].setdefault(ch_num, [])
            current_chapter = ch_num
            continue
        if current_book:
            # try to parse verse lines even if current_chapter is not yet set (handles "{1:1} ..." style)
            m_v = VERSE_PAT.match(s)
            if m_v:
                # VERSE_PAT groups: (chapter, verse) OR (verse-only), text
                ch_grp, vs_grp, verse_only_grp, txt = m_v.group(1), m_v.group(2), m_v.group(3), m_v.group(4)
                if ch_grp and vs_grp:
                    try:
                        ch_num = int(ch_grp)
                        vnum = int(vs_grp)
                    except ValueError:
                        ch_num = None
                        vnum = None
                    if ch_num:
                        # start/switch chapter if needed
                        if current_chapter != ch_num:
                            current_chapter = ch_num
                            data[current_book].setdefault(current_chapter, [])
                        if 1 <= (vnum or 0) <= 176:
                            # compute token count once for this verse (include book+chapter:verse context)
                            vtoks = count_tokens(f"{current_book} {ch_num}:{vnum} {txt}\n")
                            data[current_book][current_chapter].append((vnum, txt, vtoks))
                            continue
                elif verse_only_grp and current_chapter:
                    vnum = int(verse_only_grp)
                    if 1 <= vnum <= 176:
                        vtoks = count_tokens(f"{current_book} {current_chapter}:{vnum} {txt}\n")
                        data[current_book][current_chapter].append((vnum, txt, vtoks))
                        continue
            # treat as continuation only when we already have a chapter and at least one verse
            if current_chapter and data[current_book].get(current_chapter):
                vnum, vtxt, vtoks = data[current_book][current_chapter][-1]
                newtxt = (vtxt + " " + s).strip()
                newtoks = count_tokens(f"{current_book} {current_chapter}:{vnum} {newtxt}\n")
                data[current_book][current_chapter][-1] = (vnum, newtxt, newtoks)

    # remove empties
    for b in list(data.keys()):
        for ch in list(data[b].keys()):
            if not data[b][ch]:
                del data[b][ch]
        # don't delete a book that was explicitly parsed from the TOC;
        # keep it (possibly empty) for counting and later inspection
        # (we'll ensure a placeholder chapter below)
        if not data[b]:
            # remove only if this book was not found in the TOC
            toc_canons = {canon for (_raw, canon) in toc_parsed}
            if b not in toc_canons:
                del data[b]

    # Ensure TOC-derived canonical books appear in data (add an empty chapter placeholder
    # so the book/chapter counts reflect the TOC even if no verses were parsed)
    toc_canons = {canon for (_raw, canon) in toc_parsed}
    for canon in toc_canons:
        if canon not in data:
            data[canon] = {}
        # if no chapters recorded, add a placeholder chapter (no verses)
        if not data[canon]:
            data[canon].setdefault(1, [])

    # totals and sanity check — if we found very few verses, fall back to generic token chunking
    total_books = len(data)
    print(f"  Parsed {total_books} books")
    total_chapters = sum(len(chs) for chs in data.values())
    print(f"  Parsed {total_chapters} chapters")
    total_verses = sum(len(vs) for chs in data.values() for vs in chs.values())
    print(f"  Parsed {total_verses} verses")

    write_text_to_file(dst_dir / "_parse_report.txt",
    f"books={total_books}, chapters={total_chapters}, verses={total_verses}\n")
    # debug: write the exact book keys we parsed (one-per-line)
    write_text_to_file(dst_dir / "_parsed_books.txt", "\n".join(sorted(data.keys())))
    # write debug files to inspect what was accepted vs skipped
    write_text_to_file(dst_dir / "_book_hits_accepted.txt",
        "\n".join(f"{h} -> {b}" for h,b in accepted_book_hits))
    write_text_to_file(dst_dir / "_book_hits_skipped.txt",
        "\n".join(f"{h} -> {b}" for h,b in skipped_book_hits))
    # write TOC parse results
    write_text_to_file(dst_dir / "_toc_parsed.txt",
        "\n".join(f"{raw} -> {canon}" for raw,canon in toc_parsed))

    if total_verses < 1000:  # KJV has >31k verses; if we see very few/none, bail out
        print("[WARN] KJV parse found too few verses. Falling back to generic chunking.")
        # use a generic token chunker on raw lines
        lines = extract_plain_lines(pdf_path)
        chunk_by_tokens(lines, dst_dir, prefix="chunk")
        num_chunks = len(list(dst_dir.glob("chunk_*.txt")))
        print(f"  -> {dst_dir} ({num_chunks} chunks)")
        # optional report
        write_text_to_file(dst_dir / "_parse_report.txt",
            f"books={total_books}, chapters={total_chapters}, verses={total_verses}\nFALLBACK=GENERIC\n")
        return


    # configurable max seconds allowed per chapter before fallback
    MAX_CHAPTER_SECONDS = int(os.getenv("MAX_CHAPTER_SECONDS", "30"))

    # write chunks per chapter, token-aware with overlap
    overall_write_start = time.perf_counter()
    for book, chapters in data.items():
        book_start = time.perf_counter()
        print(f"  Writing chunks for book: {book} ({len(chapters)} chapters)...", flush=True)
        for ch_num, verse_list in chapters.items():
            chapter_start = time.perf_counter()
            buf: list[tuple[int, str, int]] = []
            toks = 0
            part = 1
            i = 0
            chunk_count = 0
            timed_out = False
            while i < len(verse_list):
                # periodic elapsed check to show progress (every 50 iterations)
                elapsed = time.perf_counter() - chapter_start
                if chunk_count and (chunk_count % 50 == 0):
                    print(f"    book={book} ch={ch_num} chunks_written={chunk_count} elapsed={elapsed:.1f}s", flush=True)

                # safety: if chapter processing is taking too long, flush remaining verses as a fallback chunk
                if elapsed > MAX_CHAPTER_SECONDS:
                    print(f"    [WARN] chapter {book} {ch_num} exceeded {MAX_CHAPTER_SECONDS}s — flushing remainder as fallback chunk", flush=True)
                    # build a single chunk from remaining verses
                    remaining = verse_list[i:]
                    if remaining:
                        header = f"{book} {ch_num}\n"
                        body = "\n".join(f"{book} {ch_num}:{v} {t}" for v, t, _ in remaining)
                        content = header + body
                        fname = f"{book.replace(' ','_')}_{ch_num:03d}_{part:02d}_TIMEDOUT.txt"
                        write_text_to_file(dst_dir / fname, content)
                    timed_out = True
                    break

                vnum, vtxt, vtok = verse_list[i]
                ltoks = vtok
                if toks + ltoks <= TARGET_TOKENS or not buf:
                    buf.append((vnum, vtxt, ltoks))
                    toks += ltoks
                    i += 1
                else:
                    header = f"{book} {ch_num}\n"
                    body = "\n".join(f"{book} {ch_num}:{v} {t}" for v, t, _ in buf)
                    content = header + body
                    fname = f"{book.replace(' ','_')}_{ch_num:03d}_{part:02d}.txt"
                    write_text_to_file(dst_dir / fname, content)
                    part += 1
                    chunk_count += 1
                    # overlap: keep the last few verses
                    buf = buf[-5:]
                    toks = sum(x[2] for x in buf)
            # final flush for this chapter if we didn't timeout
            if not timed_out and buf:
                header = f"{book} {ch_num}\n"
                body = "\n".join(f"{book} {ch_num}:{v} {t}" for v, t, _ in buf)
                content = header + body
                fname = f"{book.replace(' ','_')}_{ch_num:03d}_{part:02d}.txt"
                write_text_to_file(dst_dir / fname, content)
                chunk_count += 1
            chapter_elapsed = time.perf_counter() - chapter_start
            print(f"    finished chapter {book} {ch_num} — chunks: {chunk_count} time={chapter_elapsed:.1f}s", flush=True)
        book_elapsed = time.perf_counter() - book_start
        print(f"    finished {book} in {book_elapsed:.1f}s", flush=True)
    overall_elapsed = time.perf_counter() - overall_write_start
    print(f"  Chunk writing completed in {overall_elapsed:.1f}s (total run {time.perf_counter()-t_start_run:.1f}s)", flush=True)
    
def looks_like_kjv(stem: str) -> bool:
    s = stem.lower()
    hints = ["kjv", "kingjames", "king_james", "king-james", "holy_bible_kjv"]
    return any(h in s for h in hints)

def extract_plain_lines(pdf_path: Path) -> list[str]:
    """Generic extractor: return page text as lines without KJV parsing."""
    return [ln for ln in extract_text_from_pdf(pdf_path) if ln.strip()]


def chunk_by_tokens(lines: list[str], dst_dir: Path, prefix: str = "chunk"):
    """Generic token-aware chunker for non-KJV texts.

    lines: list of pre-extracted text lines
    dst_dir: destination directory to write chunk files
    """
    ensure_dir(dst_dir)
    # flatten lines into paragraphs (preserve spacing)
    docs = [ln.strip() for ln in lines if ln.strip()]
    buf = []
    toks = 0
    part = 1
    for ln in docs:
        ltoks = count_tokens(ln + "\n")
        if toks + ltoks <= TARGET_TOKENS or not buf:
            buf.append(ln)
            toks += ltoks
            continue
        # flush
        content = "\n".join(buf)
        fname = f"{prefix}_{part:04d}.txt"
        write_text_to_file(dst_dir / fname, content)
        part += 1
        # overlap: keep last few tokens worth of text roughly by lines
        # simple strategy: keep last 2 lines as overlap
        buf = buf[-2:]
        toks = count_tokens("\n".join(buf) + "\n")
    if buf:
        content = "\n".join(buf)
        fname = f"{prefix}_{part:04d}.txt"
        write_text_to_file(dst_dir / fname, content)
