.PHONY: dev start init install clean test migrate docker-build docker-run

# Run the FastAPI dev server with hot reload
dev:
	uv run uvicorn main:app --reload --host 127.0.0.1 --port 8000

# Run the FastAPI server in production mode
start:
	uv run uvicorn main:app --host 0.0.0.0 --port 8000

# Initialize database tables
init:
	uv run python3 -c "from vec_db import init_db; init_db(); print('DB initialized.')"

# Install all dependencies using uv
install:
	uv sync

# Run storage tests
test:
	uv run --frozen python -m pytest

# Delete vector data (vectors.bin + hnsw.index)
clean:
	rm -rf ./data

# Drop and recreate metadata table (destructive!)
migrate:
	uv run python3 -c "\
	from vec_db.database import db; \
	from sqlalchemy import text; \
	engine = db.engine; \
	conn = engine.connect(); \
	conn.execute(text('DROP TABLE IF EXISTS metadata CASCADE')); \
	conn.execute(text('DROP TABLE IF EXISTS vector_store CASCADE')); \
	conn.commit(); conn.close(); \
	from vec_db import init_db; init_db(); \
	print('Schema migrated.')"

# Build Docker image
docker-build:
	docker build -t cool-vec .

# Run Docker container (pass DB_URI and other env vars)
docker-run:
	docker run --rm -p 8000:8000 \
		--env-file .env \
		-v $(PWD)/data:/app/data \
		cool-vec

.PHONY: demo
demo:
	uv run --frozen python -m playground
