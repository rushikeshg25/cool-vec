from fastapi import FastAPI
from .routers import user, vec
from vec_db import init_db

app = FastAPI(title="Simple Vector DB API")

@app.on_event("startup")
def startup_event():
    init_db()

app.include_router(user.router)
app.include_router(vec.router)

@app.get("/")
def read_root():
    return {"message": "Welcome to the Simple Vector DB API"}
