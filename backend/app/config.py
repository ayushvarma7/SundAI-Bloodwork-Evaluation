import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = BACKEND_DIR.parent
load_dotenv(REPO_DIR / ".env")


def _bool(name: str, default: bool) -> bool:
    v = os.getenv(name)
    return default if v is None or v == "" else v.strip().lower() in {"1", "true", "yes"}


class Settings:
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "").strip()
    model: str = os.getenv("LLM_MODEL", "claude-opus-5-5")
    fallback_model: str = os.getenv("LLM_FALLBACK_MODEL", "claude-opus-4-8")
    max_concurrency: int = int(os.getenv("LLM_MAX_CONCURRENCY", "4"))
    max_tokens: int = int(os.getenv("LLM_MAX_TOKENS", "16000"))
    # Mock when explicitly asked OR when no key is present
    mock_llm: bool = _bool("MOCK_LLM", False) or not os.getenv("ANTHROPIC_API_KEY", "").strip()
    # Cache real LLM responses on disk so identical requests never spend tokens twice
    llm_cache: bool = _bool("LLM_CACHE", True)
    # Download open-access evidence PDFs (evidence/papers.csv) on first start if the library is empty
    auto_fetch_corpus: bool = _bool("AUTO_FETCH_CORPUS", True)
    # "rules" = deterministic guideline engine (rules/rule_table.csv); "llm" = Claude reference analyst
    analysis_mode: str = os.getenv("ANALYSIS_MODE", "rules").strip().lower()
    # Datasets imported into the case store on startup (once; re-imported when the file changes)
    auto_import_data: bool = _bool("AUTO_IMPORT_DATA", True)
    nhanes_file: Path = REPO_DIR / "data" / "processed" / "nhanes_dm.parquet"
    synthetic_file: Path = REPO_DIR / "data" / "synthetic" / "patients.json"
    # Guard against accidentally sending thousands of cases to the LLM doctor panel
    max_cases_per_run: int = int(os.getenv("MAX_CASES_PER_RUN", "25"))
    storage_dir: Path = Path(os.getenv("STORAGE_DIR", str(BACKEND_DIR / "storage")))
    prompts_dir: Path = BACKEND_DIR / "prompts"
    papers_dir: Path = Path(os.getenv("PAPERS_DIR", str(BACKEND_DIR / "corpus" / "papers")))
    manifest_file: Path = Path(os.getenv("MANIFEST_FILE", str(BACKEND_DIR / "corpus" / "manifest.json")))
    retrieval_per_query: int = 5
    evidence_max_chunks: int = 16
    evidence_max_per_doc: int = 4
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    disclaimer: str = ("Decision support only, not medical advice or a diagnosis. "
                       "Discuss every item with a licensed clinician.")
    # USD per million tokens: input, output, cache read, cache write
    prices: dict = {
        "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),
        "claude-opus-4-8": (5.0, 25.0, 0.50, 6.25),
    }


settings = Settings()
