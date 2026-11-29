from fastapi import APIRouter

from ..config import settings
from ..corpus.index import INDEX
from ..models import Health

router = APIRouter(tags=["health"])


@router.get("/health", response_model=Health)
def get_health() -> Health:
    return Health(api_key_configured=bool(settings.anthropic_api_key), mock_llm=settings.mock_llm,
                  model=settings.model, corpus_documents=len(INDEX.docs),
                  corpus_chunks=len(INDEX.chunks_by_id), index_ready=INDEX.ready)
