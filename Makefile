# One-time:  cp .env.example .env   (paste your ANTHROPIC_API_KEY)
# Then:      make setup && make dev   → open http://localhost:5173

.PHONY: help setup dev backend frontend corpus data rules-report test contract check-env

help:
	@echo "make setup     install backend (uv) + frontend (npm) dependencies"
	@echo "make dev       run backend :8000 and frontend :5173 together"
	@echo "make corpus    rebuild the search index from backend/corpus/papers/*.pdf"
	@echo "make data      (re)import NHANES + synthetic datasets into the case store (also automatic on first start)"
	@echo "make rules-report  run all guideline rules over every stored case; summary + storage/reports/rules_report.json"
	@echo "make test      backend tests (mock LLM, free) + frontend build"
	@echo "make contract  validate contracts/examples against contracts/openapi.yaml"

check-env:
	@command -v uv >/dev/null || (echo "Install uv: curl -LsSf https://astral.sh/uv/install.sh | sh" && exit 1)
	@command -v npm >/dev/null || (echo "Install Node.js 20+ from https://nodejs.org" && exit 1)
	@test -f .env || (cp .env.example .env && echo "Created .env: paste your ANTHROPIC_API_KEY into it, then re-run." && exit 1)
	@grep -Eq '^ANTHROPIC_API_KEY=.+' .env || echo "WARNING: ANTHROPIC_API_KEY is empty, so the app runs in MOCK mode (fake plans)."

setup: check-env
	cd backend && uv sync
	cd frontend && npm install

dev: check-env
	$(MAKE) -j2 backend frontend

backend:
	cd backend && uv run uvicorn app.main:app --reload --port 8000

frontend:
	cd frontend && npm run dev

corpus:
	cd backend && uv run python -m app.corpus.build_index

data:
	cd backend && uv run python -m app.data.datasets --force

rules-report:
	cd backend && uv run python -m app.data.rules_report

test:
	cd backend && MOCK_LLM=true uv run pytest -q
	cd frontend && npm run build

contract:
	uv run --with pyyaml --with jsonschema python contracts/validate_examples.py
