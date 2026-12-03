import csv
import io
import json
import logging
import threading
from contextlib import asynccontextmanager

from fastapi import Body, Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from . import db, providers, runner
from .auth import require_key
from .config import settings
from .outreach import routes as outreach_routes
from .outreach import scheduler, store as outreach_store
from .schemas import SearchParams

logging.basicConfig(level=logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init_db()
    outreach_store.init_schema()
    stop = threading.Event()
    worker = None
    if settings.run_scheduler:
        worker = threading.Thread(target=scheduler.run_forever, args=(stop,), name="sender", daemon=True)
        worker.start()
    yield
    stop.set()


app = FastAPI(title="Prospector API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_list,
    allow_methods=["*"],
    allow_headers=["*"],
)


api = Depends(require_key)
app.include_router(outreach_routes.router)
app.include_router(outreach_routes.public)


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/config", dependencies=[api])
def config():
    return {
        "llm": bool(settings.gemini_api_key),
        "discovery": providers.has_discovery(),
        "apollo": bool(settings.apollo_api_key),
        "hunter": bool(settings.hunter_api_key),
        "model": settings.llm_model,
    }


@app.get("/api/profile", dependencies=[api])
def get_profile():
    return db.get_profile()


@app.put("/api/profile", dependencies=[api])
def put_profile(data: dict = Body(...)):
    if len(json.dumps(data)) > 50_000:
        raise HTTPException(413, "Profile too large")
    db.save_profile(data)
    return data


@app.post("/api/searches", dependencies=[api], status_code=201)
def create_search(params: SearchParams):
    if not settings.gemini_api_key:
        raise HTTPException(400, "GEMINI_API_KEY is not set on the server")
    if not providers.has_discovery():
        raise HTTPException(400, "SERPER_API_KEY is not set on the server")
    sid = db.create_search(params.model_dump())
    runner.submit(sid)
    return {"id": sid}


@app.get("/api/searches", dependencies=[api])
def list_searches():
    return db.list_searches()


@app.get("/api/searches/{sid}", dependencies=[api])
def get_search(
    sid: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    q: str = "",
    kind: str = "all",
    contact_only: bool = False,
):
    row = db.get_search_row(sid)
    if not row:
        raise HTTPException(404, "Search not found")
    row["stats"] = db.stats(sid)
    if row["status"] in {"queued", "running"}:
        total = 0
        row["leads"] = []
    else:
        total = db.count_leads(sid, query=q, kind=kind, contact_only=contact_only)
        row["leads"] = db.get_leads(
            sid,
            limit=page_size,
            offset=(page - 1) * page_size,
            query=q,
            kind=kind,
            contact_only=contact_only,
        )
    row["pagination"] = {
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": max(1, (total + page_size - 1) // page_size),
    }
    row["logs"] = db.get_logs(sid)
    return row


@app.delete("/api/searches/{sid}", dependencies=[api], status_code=204)
def delete_search(sid: str):
    db.delete_search(sid)


@app.get("/api/searches/{sid}/export.csv", dependencies=[api])
def export_csv(sid: str):
    if not db.get_search_row(sid):
        raise HTTPException(404, "Search not found")
    buf = io.StringIO()
    w = csv.writer(buf)
    cols = ["kind", "opening", "full_name", "title", "company", "location", "linkedin_url",
            "author_url", "email", "email_status", "phone", "score", "fit_reason"]
    w.writerow(cols)
    for l in db.get_leads(sid):
        w.writerow([l[c] if l[c] is not None else "" for c in cols])
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="leads-{sid}.csv"'},
    )