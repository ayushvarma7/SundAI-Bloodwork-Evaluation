import hashlib
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from ..corpus.build_index import chunk_document, pdf_title
from ..corpus.index import INDEX, pdf_path
from ..models import Chunk, DocumentSummary, SearchHit, SearchRequest, now

router = APIRouter(tags=["corpus"])


@router.get("/corpus/documents", response_model=list[DocumentSummary])
def list_documents() -> list[DocumentSummary]:
    return sorted(INDEX.docs.values(), key=lambda d: (d.year is None, -(d.year or 0), d.title))


@router.post("/corpus/documents", response_model=DocumentSummary, status_code=201)
async def upload_document(file: UploadFile = File(...), title: str | None = Form(None)) -> DocumentSummary:
    data = await file.read()
    if not data.startswith(b"%PDF"):
        raise HTTPException(400, "File is not a PDF")
    doc_id = "up_" + hashlib.sha256(data).hexdigest()[:8]
    dest = pdf_path(doc_id)
    dest.write_bytes(data)
    doc = DocumentSummary(doc_id=doc_id,
                          title=(title or "").strip() or pdf_title(dest) or Path(file.filename or doc_id).stem,
                          source="upload", pages=0, n_chunks=0, added_at=now())
    try:
        doc, chunks = chunk_document(dest, doc)
    except Exception as e:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, f"Could not read PDF: {e}")
    if not chunks:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, "No extractable text in this PDF (scanned image?)")
    return INDEX.add_document(doc, chunks)


@router.get("/corpus/documents/{doc_id}/pdf")
def get_document_pdf(doc_id: str) -> FileResponse:
    p = pdf_path(doc_id)
    if doc_id not in INDEX.docs or not p.exists():
        raise HTTPException(404, "document not found")
    return FileResponse(p, media_type="application/pdf")


@router.get("/corpus/chunks/{chunk_id}", response_model=Chunk)
def get_chunk(chunk_id: str) -> Chunk:
    chunk = INDEX.get_chunk(chunk_id)
    if chunk is None:
        raise HTTPException(404, "chunk not found")
    return chunk


@router.post("/corpus/search", response_model=list[SearchHit])
def search(req: SearchRequest) -> list[SearchHit]:
    return INDEX.search(req.query, req.k)
