import argparse
from pathlib import Path
from make_chunks import chunk_kjv, extract_plain_lines, looks_like_kjv, chunk_by_tokens
from utils import DATA_DIR, OUT_DIR, ensure_dir, write_text_to_file

def process_pdf(pdf_path: Path, src_root: Path, out_root: Path):
    rel = pdf_path.relative_to(src_root)                   # e.g. Christianity/The-Holy-Bible-King-James-Version.pdf
    stem = pdf_path.stem                                   # e.g. The-Holy-Bible-King-James-Version
    dst  = out_root / rel.parent / stem                    # chunks/Christianity/The-Holy-Bible-King-James-Version
    ensure_dir(dst)

    if looks_like_kjv(stem):
        print(f"[KJV] {rel}")
        chunk_kjv(pdf_path, dst)
    else:
        print(f"[GEN] {rel}")
        lines = extract_plain_lines(pdf_path)
        # Use the generic token-aware chunker to produce multiple .txt chunks
        prefix = stem.replace(" ", "_")
        chunk_by_tokens(lines, dst, prefix=prefix)
        # report how many chunks were created; if none, fall back to a single raw file
        num_chunks = len(list(dst.glob(f"{prefix}_*.txt")))
        if num_chunks == 0:
            print("  [WARN] chunk_by_tokens produced no chunks; writing raw file as fallback")
            write_text_to_file(dst / f"{stem}_raw.txt", "\n".join(lines))
        else:
            print(f"  created {num_chunks} chunks")

    print(f"  -> {dst}")

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", type=str, default=str(DATA_DIR), help="Top folder of the corpus (contains religion subfolders)")
    ap.add_argument("--out", type=str, default=str(OUT_DIR), help="Output base folder")
    args = ap.parse_args()

    src_root = Path(args.src).expanduser().resolve()
    out_root = Path(args.out).expanduser().resolve()
    ensure_dir(out_root)

    if src_root.is_file() and src_root.suffix.lower() == ".pdf":
        process_pdf(src_root, src_root.parent, out_root)
        return

    pdfs = list(src_root.rglob("*.pdf"))  # recursive
    if not pdfs:
        print(f"[!] No PDFs under {src_root}")
        return

    print(f"[i] Found {len(pdfs)} PDFs under {src_root}")
    for pdf in pdfs:
        process_pdf(pdf, src_root, out_root)

if __name__ == "__main__":
    main()