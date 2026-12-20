"""Get Jobs - Python edition entry point.

Serves both the REST API and the server-rendered management UI.
Start with ./start.sh (API on 9527, UI mirror on 6866).
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from getjobs import api, web

app = FastAPI(title="Get Jobs (Python)", version="3.0.0-py",
              description="FastAPI + sqlite3 + Jinja2 全 Python 实现")

app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"],
                    allow_headers=["*"])

for r in api.all_routers():
    app.include_router(r)
app.include_router(web.web)
web.mount_static(app)


@app.get("/api/version")
def version():
    return {"implementation": "python", "version": "3.0.0-py",
            "stack": ["FastAPI", "uvicorn", "sqlite3", "Jinja2"]}
