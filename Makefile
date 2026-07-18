.PHONY: dev backend frontend test test-docker lint check sandbox-image

backend:
	cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000

frontend:
	cd frontend && npm run dev

test:
	cd backend && .venv/bin/python -m pytest tests -q -m "not docker and not llm"

test-docker:
	cd backend && .venv/bin/python -m pytest tests -q -m docker

lint:
	cd backend && .venv/bin/ruff check app tests
	cd frontend && npx tsc -b

check: lint test

sandbox-image:
	docker build -t datasohbet-executor:latest backend/app/sandbox/executor_image
