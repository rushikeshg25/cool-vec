.PHONY: dev start init install clean test migrate

# Run the FastAPI dev server with hot reload
dev:
	uvicorn main:app --reload --host 127.0.0.1 --port 8000

# Run the FastAPI server in production mode
start:
	uvicorn main:app --host 0.0.0.0 --port 8000

# Initialize database tables
init:
	python3 -c "from vec_db import init_db; init_db(); print('DB initialized.')"

# Install all dependencies
install:
	pip3 install -e . && pip3 install numpy hnswlib

# Run storage tests
test:
	python3 /tmp/test_vec_store.py && python3 /tmp/test_vecdb.py

# Delete vector data (vectors.bin + hnsw.index)
clean:
	rm -rf ./data

# Drop and recreate metadata table (destructive!)
migrate:
	python3 -c "\
	from vec_db.database import db; \
	from sqlalchemy import text; \
	engine = db.engine; \
	conn = engine.connect(); \
	conn.execute(text('DROP TABLE IF EXISTS metadata CASCADE')); \
	conn.execute(text('DROP TABLE IF EXISTS vector_store CASCADE')); \
	conn.commit(); conn.close(); \
	from vec_db import init_db; init_db(); \
	print('Schema migrated.')"
