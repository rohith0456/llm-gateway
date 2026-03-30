# ══════════════════════════════════════════════════════════════════════════════
# LLM Context & Routing Gateway — Makefile
# ══════════════════════════════════════════════════════════════════════════════

.PHONY: help install dev lint type-check test test-unit test-integration \
        test-coverage build docker-build docker-up docker-down \
        docker-up-obs load-test clean format

PYTHON := python3
PIP    := pip
APP    := app.main:app
PORT   := 8000

# ── Help ──────────────────────────────────────────────────────────────────────
help:
	@echo ""
	@echo "LLM Context & Routing Gateway"
	@echo "────────────────────────────────────────────"
	@echo "  make install          Install all dependencies"
	@echo "  make dev              Run dev server with hot reload"
	@echo "  make lint             Run ruff linter"
	@echo "  make format           Auto-format with ruff"
	@echo "  make type-check       Run mypy type checks"
	@echo "  make test             Run all tests"
	@echo "  make test-unit        Run unit tests only"
	@echo "  make test-integration Run integration tests only"
	@echo "  make test-coverage    Run tests with coverage report"
	@echo "  make build            Build Docker image"
	@echo "  make docker-up        Start all services (docker-compose)"
	@echo "  make docker-down      Stop all services"
	@echo "  make docker-up-obs    Start with observability stack"
	@echo "  make load-test        Run Locust load test (interactive)"
	@echo "  make clean            Remove build artifacts"
	@echo ""

# ── Development ───────────────────────────────────────────────────────────────
install:
	$(PIP) install --upgrade pip
	$(PIP) install -e ".[dev]"

dev:
	uvicorn $(APP) --host 0.0.0.0 --port $(PORT) --reload --log-level info

# ── Code Quality ─────────────────────────────────────────────────────────────
lint:
	ruff check app/ tests/

format:
	ruff format app/ tests/
	ruff check --fix app/ tests/

type-check:
	mypy app/ --ignore-missing-imports

# ── Testing ───────────────────────────────────────────────────────────────────
test:
	pytest tests/ -v

test-unit:
	pytest tests/unit/ -v

test-integration:
	pytest tests/integration/ -v

test-coverage:
	pytest tests/ --cov=app --cov-report=html --cov-report=term-missing -v
	@echo "Coverage report: htmlcov/index.html"

# Run a quick smoke test against a running instance
smoke-test:
	@echo "Testing /v1/health..."
	curl -s http://localhost:$(PORT)/v1/health | python3 -m json.tool
	@echo ""
	@echo "Testing /v1/evaluate..."
	curl -s -X POST http://localhost:$(PORT)/v1/evaluate \
		-H "Content-Type: application/json" \
		-d '{"query":"why does login fail","context":"The session token expired causing 401 errors"}' \
		| python3 -m json.tool

# ── Docker ────────────────────────────────────────────────────────────────────
build:
	docker build -t llm-gateway:latest .

docker-up:
	cp -n .env.example .env || true
	docker-compose up -d postgres redis gateway
	@echo "Gateway running at http://localhost:8000"
	@echo "Docs: http://localhost:8000/docs"

docker-down:
	docker-compose down

docker-up-obs:
	cp -n .env.example .env || true
	docker-compose --profile observability up -d
	@echo "Gateway: http://localhost:8000"
	@echo "Prometheus: http://localhost:9090"
	@echo "Jaeger UI: http://localhost:16686"

docker-up-local:
	cp -n .env.example .env || true
	docker-compose --profile local-models up -d
	@echo "Ollama available at http://localhost:11434"

docker-logs:
	docker-compose logs -f gateway

docker-ps:
	docker-compose ps

# ── Database ─────────────────────────────────────────────────────────────────
db-migrate:
	alembic upgrade head

db-revision:
	alembic revision --autogenerate -m "$(MSG)"

db-downgrade:
	alembic downgrade -1

# ── Load Testing ─────────────────────────────────────────────────────────────
load-test:
	locust -f tests/load/locustfile.py --host=http://localhost:$(PORT)

load-test-headless:
	locust -f tests/load/locustfile.py --host=http://localhost:$(PORT) \
		--headless -u 20 -r 2 --run-time 60s \
		--html=load_test_report.html

# ── Cleanup ───────────────────────────────────────────────────────────────────
clean:
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name ".pytest_cache" -exec rm -rf {} + 2>/dev/null || true
	find . -type d -name "htmlcov" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	find . -type f -name ".coverage" -delete 2>/dev/null || true
	rm -f test.db load_test_report.html
	@echo "Cleaned."
