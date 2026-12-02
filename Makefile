.PHONY: up down api frontend test eval-replay eval-live

up:
	docker compose up -d postgres

down:
	docker compose down

api:
	uv run uvicorn sdr_agent.api.main:app --host 127.0.0.1 --port 8000 --reload

frontend:
	cd frontend && npm run dev

test:
	uv run pytest -v

eval-replay:
	uv run python -m evals.run_evals --mode replay

eval-live:
	uv run python -m evals.run_evals --mode live --limit 5
