.PHONY: help setup data migrate run-api run-worker run-dashboard run test benchmark load-test docker-up docker-down clean

PYTHON ?= python
VENV_DIR ?= .venv

help:
	@echo "SafeCall AI - Available Commands:"
	@echo "  make setup          Create virtual environment and install pinned dependencies"
	@echo "  make data           Generate 5,000+ synthetic conversations (train/val/test)"
	@echo "  make migrate        Run Alembic database migrations"
	@echo "  make run-api        Start FastAPI backend server"
	@echo "  make run-worker     Start Redis async worker"
	@echo "  make run-dashboard  Start Streamlit monitoring dashboard"
	@echo "  make run            Run end-to-end local verification (data + API + sample pipeline)"
	@echo "  make test           Run full Pytest suite"
	@echo "  make benchmark      Run throughput, latency, and F1 evaluation benchmarks"
	@echo "  make docker-up      Start all services via Docker Compose"
	@echo "  make docker-down    Stop all Docker Compose services"

setup:
	$(PYTHON) -m venv $(VENV_DIR)
	$(VENV_DIR)/bin/pip install --upgrade pip
	$(VENV_DIR)/bin/pip install -r requirements.txt

data:
	$(PYTHON) scripts/generate_data.py --size 5000 --seed 42

migrate:
	alembic upgrade head

run-api:
	uvicorn src.main:app --host 0.0.0.0 --port 8000

run-worker:
	$(PYTHON) -m src.workers.worker

run-dashboard:
	streamlit run src/dashboard/app.py --server.port 8501 --server.address 0.0.0.0

run:
	$(PYTHON) scripts/run_benchmark.py --quick

test:
	pytest -v --tb=short

benchmark:
	$(PYTHON) scripts/run_benchmark.py --size 1000 --workers 4

load-test:
	$(PYTHON) scripts/run_load_test.py --users 20 --duration 15

docker-up:
	docker compose up --build -d

docker-down:
	docker compose down

clean:
	rm -rf .pytest_cache __pycache__ .coverage htmlcov
