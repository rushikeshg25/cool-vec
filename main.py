from fastapi import FastAPI
from vec_db import init_db
from api.routers import user, vec

app = FastAPI(title="Vector DB API")

@app.on_event("startup")
def on_startup():
    init_db()

app.include_router(user.router)
app.include_router(vec.router)
