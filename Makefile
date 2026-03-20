.PHONY: dev start init install

# Run the FastAPI dev server with hot reload
dev:
	uvicorn main:app --reload --host 127.0.0.1 --port 8000

# Run the FastAPI server in production mode
start:
	uvicorn main:app --host 0.0.0.0 --port 8000

# Initialize database tables
init:
	python -c "from vec_db import init_db; init_db(); print('DB initialized.')"

# Install all dependencies
install:
	pip install -e ".[dev]"
