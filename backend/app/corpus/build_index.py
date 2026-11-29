"""Index the local paper library.

Usage:  uv run python -m app.corpus.build_index

Reads every PDF in settings.papers_dir (plus optional settings.manifest_file),
copies it to storage/corpus/pdfs/<doc_id>.pdf, chunks it, and rewrites
documents.json + chunks.jsonl. Previously uploaded documents are kept.
"""
import json
import logging
import re
import shutil
from pathlib import Path

from pypdf import PdfReader

from .. import storage
from ..config import settings
from ..models import Chunk, DocumentSummary, now
from .index import chunks_path, documents_path, pdf_path
from .fetch import pdf_format
from .pdf import chunk_pages, extract_pages

log = logging.getLogger("build_index")


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "doc"


def pdf_title(path: Path) -> str | None:
    try:
        meta = PdfReader(str(path)).metadata
        title = (meta.title or "").strip() if meta else ""
        return title if len(title) > 8 else None
    except Exception:
        return None


def load_manifest() -> dict[str, dict]:
    if not settings.manifest_file.exists():
        return {}
    data = json.loads(settings.manifest_file.read_text())
    return {p["file"]: p for p in data.get("papers", []) if "file" in p}


def chunk_document(path: Path, doc: DocumentSummary) -> tuple[DocumentSummary, list[Chunk]]:
    pages = extract_pages(path)
    chunks = [Chunk(**c) for c in chunk_pages(doc.doc_id, doc.title, pages)]
    return doc.model_copy(update={"pages": len(pages), "n_chunks": len(chunks)}), chunks


def library_files() -> list[Path]:
    return sorted(settings.papers_dir.glob("*.pdf")) if settings.papers_dir.exists() else []


def needs_rebuild() -> bool:
    """True if the library files and the index disagree (a PDF added, removed, or its metadata changed)."""
    files = library_files()
    if not files:                       # no library on disk: never wipe an existing index
        return False
    indexed = {d["doc_id"]: d for d in (storage.read_json(documents_path()) or [])}
    manifest = load_manifest()
    expected = set()
    for f in files:
        entry = manifest.get(f.name, {})
        doc_id = entry.get("doc_id") or entry.get("pmcid") or slug(f.stem)
        expected.add(doc_id)
        if doc_id not in indexed or indexed[doc_id].get("format", "upload") != (entry.get("format") or indexed[doc_id].get("format", "upload")):
            return True
    return any(d not in expected and not d.startswith("up_") for d in indexed)


def main() -> tuple[int, int]:
    manifest = load_manifest()
    previous = {d["doc_id"]: DocumentSummary(**d) for d in (storage.read_json(documents_path()) or [])}
    docs: list[DocumentSummary] = []
    all_chunks: list[Chunk] = []
    rule_links: dict[str, list[str]] = {}
    seen: set[str] = set()

    for f in library_files():
        entry = manifest.get(f.name, {})
        doc_id = entry.get("doc_id") or entry.get("pmcid") or slug(f.stem)
        if doc_id in seen:
            log.warning("duplicate doc_id %s (%s) skipped", doc_id, f.name)
            continue
        try:
            dest = pdf_path(doc_id)
            if dest.resolve() != f.resolve():
                shutil.copyfile(f, dest)
            doc = DocumentSummary(
                doc_id=doc_id,
                title=entry.get("title") or pdf_title(f) or f.stem.replace("_", " "),
                source="pmc" if entry.get("pmcid") else "upload",
                pmcid=entry.get("pmcid"),
                year=entry.get("year"),
                journal=entry.get("journal"),
                format=(entry.get("format") or pdf_format(f)) if entry.get("pmcid") else "upload",
                citation=entry.get("citation"),
                source_url=entry.get("source_url")
                or (f"https://pmc.ncbi.nlm.nih.gov/articles/{entry['pmcid']}/" if entry.get("pmcid") else None),
                pages=0, n_chunks=0,
                added_at=previous[doc_id].added_at if doc_id in previous else now(),
            )
            doc, chunks = chunk_document(dest, doc)
        except Exception as e:  # unreadable PDF: skip, never crash
            log.warning("skipping %s: %s", f.name, e)
            continue
        seen.add(doc_id)
        docs.append(doc)
        all_chunks += chunks
        if entry.get("rule_ids"):
            rule_links[doc_id] = list(entry["rule_ids"])

    # keep documents uploaded through the API
    for doc_id, doc in previous.items():
        # only genuine API uploads ("up_<sha8>") survive; anything else must come from papers_dir + manifest
        if doc_id in seen or not doc_id.startswith("up_") or not pdf_path(doc_id).exists():
            continue
        try:
            doc, chunks = chunk_document(pdf_path(doc_id), doc)
            docs.append(doc)
            all_chunks += chunks
            seen.add(doc_id)
        except Exception as e:
            log.warning("skipping uploaded %s: %s", doc_id, e)

    storage.write_json(documents_path(), docs)
    chunks_path().write_text("".join(c.model_dump_json() + "\n" for c in all_chunks))
    storage.write_json(storage.path("corpus", "rule_links.json"), rule_links)
    print(f"indexed {len(docs)} docs, {len(all_chunks)} chunks")
    return len(docs), len(all_chunks)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
