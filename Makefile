DB_URL ?= postgresql://firstpass:firstpass@localhost:5433/firstpass
PY ?= python3

.PHONY: install db-up db-down db-schema test test-db lint data render api

install:            ## Install the backend with dev tools
	cd backend && $(PY) -m pip install -e ".[dev]"

db-up:              ## Start Postgres + pgvector on localhost:5433
	docker compose up -d --wait db

db-down:
	docker compose down

db-schema: db-up    ## Apply the schema
	cd backend && DATABASE_URL=$(DB_URL) $(PY) -c "from firstpass import db; db.apply_schema(db.connect())"

test:               ## Unit tests (schema tests skip without a database)
	cd backend && $(PY) -m pytest -q

test-db: db-up      ## All tests, including the schema against real Postgres
	cd backend && TEST_DATABASE_URL=$(DB_URL) $(PY) -m pytest -q

lint:
	cd backend && ruff check .

data:               ## Validate case facts and regenerate answer keys
	cd backend && for f in ../data/cases/*/case_facts.yaml; do $(PY) -m firstpass.synthetic.casefacts $$f --write || exit 1; done

render:             ## Render case PDFs to data/cases/<case>/rendered/ (git-ignored)
	cd backend && for f in ../data/cases/*/case_facts.yaml; do $(PY) -m firstpass.synthetic.render $$f || exit 1; done

api:                ## Run the API locally on :8000
	cd backend && DATABASE_URL=$(DB_URL) uvicorn firstpass.main:app --reload --port 8000
