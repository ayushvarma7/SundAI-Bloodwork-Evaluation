"""PDF -> cleaned page text -> page-aware word-window chunks."""
import logging
import re
from pypdf import PdfReader

logging.getLogger("pypdf").setLevel(logging.ERROR)   # silences noisy font warnings

REF_HEADING = re.compile(r"^\s*(references|bibliography|literature cited)\s*$", re.I | re.M)


def clean(text: str) -> str:
    text = text.replace("\u00ad", "")                     # soft hyphen
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)           # de-hyphenate line breaks
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n\n", text)
    return text.strip()


def extract_pages(pdf_path) -> list[str]:
    """Return cleaned text per page (index 0 = page 1). Stops at the reference list."""
    pages = []
    for i, page in enumerate(PdfReader(str(pdf_path)).pages):
        t = clean(page.extract_text() or "")
        m = REF_HEADING.search(t)
        if m and i >= 2:                                   # references heading after page 2
            pages.append(t[: m.start()].strip())
            break
        pages.append(t)
    return pages


def chunk_pages(doc_id: str, doc_title: str, pages: list[str],
                size: int = 350, overlap: int = 60) -> list[dict]:
    """Word windows within a page; pages with < 80 words are merged with the next page."""
    chunks, n = [], 0
    buf_words, buf_start = [], None
    for page_no, text in enumerate(pages, start=1):
        words = text.split()
        if buf_start is None:
            buf_start = page_no
        buf_words += words
        if len(buf_words) < 80 and page_no < len(pages):
            continue
        step = size - overlap
        for s in range(0, max(len(buf_words) - overlap, 1), step):
            piece = " ".join(buf_words[s:s + size])
            if len(piece.split()) < 30:
                continue
            chunks.append({"chunk_id": f"{doc_id}:p{buf_start}:c{n}", "doc_id": doc_id,
                           "doc_title": doc_title, "page_start": buf_start,
                           "page_end": page_no, "text": piece})
            n += 1
        buf_words, buf_start = [], None
    return chunks
