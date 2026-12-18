"""Legwork on http://127.0.0.1:8115 (loopback only). Nothing is sent without a click on that message."""

import json
import os
import random
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
from legwork import core  # noqa: E402
from legwork import map as basemap  # noqa: E402

DATA = ROOT / "data"
DATA.mkdir(exist_ok=True)
S = core.Store(str(DATA / "legwork.db"))
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
app.mount("/static", StaticFiles(directory="static"))


@app.middleware("http")
async def guard(request: Request, call_next):
    h = request.headers
    if h.get("sec-fetch-site") in {"cross-site", "same-site"} or (
        "origin" in h and h["origin"] != "http://" + h["host"]
    ):
        return PlainTextResponse("Only same-origin requests are accepted.", 403)
    r = await call_next(request)
    r.headers["Content-Security-Policy"] = (
        "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; object-src 'none'"
    )
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    return r


class Job(BaseModel):
    title: str
    description: str
    area: str
    when: str = ""
    budget: str = ""
    category: str = ""
    lat: float | None = None
    lon: float | None = None
    radius_km: float = 8
    source: str = "osm"  # osm | demo | list
    businesses: list[dict] = []  # for source=list
    sender_name: str = ""
    sender_phone: str = ""


class Reply(BaseModel):
    biz: str
    text: str


def load(jid):
    r = S.rows("select data from jobs where id=?", jid)
    if not r:
        raise HTTPException(404, "No such job.")
    return json.loads(r[0][0])


def view(jid):
    job = load(jid)
    msgs = [
        dict(id=i, biz=b, channel=c, status=s, **json.loads(d))
        for i, b, c, d, s in S.rows(
            "select id,biz,channel,data,status from msgs where job=? order by channel='call', at",
            jid,
        )
    ]
    reps = [
        {"id": i, "biz": b, "text": t, "parsed": json.loads(p), "at": a}
        for i, b, t, p, a in S.rows(
            "select id,biz,text,parsed,at from replies where job=? order by at", jid
        )
    ]
    return {
        "job": job,
        "messages": msgs,
        "replies": reps,
        "comparison": core.compare(job["businesses"], reps),
        "sending": {k: bool(v) for k, v in core.config().items()},
    }


@app.get("/", response_class=HTMLResponse)
def index():
    return (ROOT / "pages" / "index.html").read_text(encoding="utf-8")


@app.get("/api/jobs")
def jobs():
    return [
        dict(id=i, **{k: json.loads(d)[k] for k in ("title", "area", "category")})
        for i, d in S.rows("select id,data from jobs order by at desc limit 30")
    ]


@app.post("/api/jobs")
def create(j: Job):
    cat = j.category or core.classify(j.title + " " + j.description)
    if j.source == "demo":
        bizs = json.loads((ROOT / "samples" / "demo-businesses.json").read_text())
    elif j.source == "list":
        bizs = [dict(id=f"list:{k}", source="Your list", **b) for k, b in enumerate(j.businesses)]
    else:
        try:
            lat, lon = (j.lat, j.lon) if j.lat is not None else core.geocode(j.area)
            bizs = core.find_businesses(cat, lat, lon, int(j.radius_km * 1000))
        except Exception as e:
            raise HTTPException(
                502,
                f"Business search failed ({str(e)[:120]}). Try again, paste your own list, or use the demo.",
            ) from e
    if not bizs:
        raise HTTPException(
            404,
            "No businesses with a phone or email found nearby. Widen the radius or paste a list.",
        )
    if j.source == "demo":
        lat, lon = 40.5822, 22.9510
    elif j.source == "list":
        try:
            lat, lon = (j.lat, j.lon) if j.lat is not None else core.geocode(j.area)
        except Exception:
            lat = lon = None
    jid = core.new_id()
    job = {
        "id": jid,
        "title": j.title,
        "description": j.description,
        "area": j.area,
        "when": j.when,
        "budget": j.budget,
        "category": cat,
        "businesses": bizs,
        "center": [lat, lon] if lat is not None else None,
    }
    S.put("jobs", (jid, json.dumps(job), time.time()))
    sender = {"name": j.sender_name, "phone": j.sender_phone}
    for b in bizs:
        ch = "email" if b.get("email") else "sms" if b.get("phone") else None
        if ch:
            S.put(
                "msgs",
                (
                    core.new_id(),
                    jid,
                    b["id"],
                    ch,
                    json.dumps(
                        dict(
                            to=b.get(ch if ch == "email" else "phone"),
                            **core.draft(job, b, ch, sender),
                        )
                    ),
                    "draft",
                    time.time(),
                ),
            )
        if b.get("phone"):
            S.put(
                "msgs",
                (
                    core.new_id(),
                    jid,
                    b["id"],
                    "call",
                    json.dumps(dict(to=b["phone"], **core.draft(job, b, "call", sender))),
                    "script",
                    time.time(),
                ),
            )
    return view(jid)


@app.get("/api/jobs/{jid}/map")
def job_map(jid: str):
    job = load(jid)
    if not job.get("center"):
        raise HTTPException(404, "No location for this job.")
    m = basemap.basemap(*job["center"])
    pins = [
        {
            "id": b["id"],
            "name": b["name"],
            "x": basemap.place(m, b["lat"], b["lon"])[0],
            "y": basemap.place(m, b["lat"], b["lon"])[1],
        }
        for b in job["businesses"]
        if b.get("lat")
    ]
    you = basemap.place(m, *job["center"])
    return {
        "image": m["image"],
        "attribution": m["attribution"],
        "pins": pins,
        "you": {"x": you[0], "y": you[1]},
        "aspect": m["w"] / m["h"],
    }


@app.get("/api/jobs/{jid}")
def get(jid: str):
    return view(jid)


@app.post("/api/msgs/{mid}/approve")
def approve(mid: str):
    r = S.rows("select job,biz,channel,data,status from msgs where id=?", mid)
    if not r:
        raise HTTPException(404)
    jid, biz, ch, d, st = r[0]
    m = json.loads(d)
    cfg = core.config()
    if st not in ("draft", "failed"):
        raise HTTPException(409, "Already handled.")
    try:
        if ch == "email" and cfg["email"]:
            core.send_email(m["to"], m["subject"], m["body"], cfg["email"])
            st = "sent"
        elif ch == "sms" and cfg["sms"]:
            core.send_sms(m["to"], m["body"], cfg["sms"])
            st = "sent"
        else:
            st = "approved"  # no sender configured: copy it and send it yourself
    except Exception as e:
        st = "failed"
        m["error"] = str(e)[:200]
    S.put("msgs", (mid, jid, biz, ch, json.dumps(m), st, time.time()))
    return view(jid)


@app.post("/api/jobs/{jid}/replies")
def reply(jid: str, r: Reply):
    S.put(
        "replies",
        (core.new_id(), jid, r.biz, r.text, json.dumps(core.parse_reply(r.text)), time.time()),
    )
    return view(jid)


@app.post("/api/jobs/{jid}/demo-replies")
def demo_replies(jid: str):
    """Fills the comparison with plausible replies so the flow can be tried end to end (demo jobs only)."""
    job = load(jid)
    if not all(b["id"].startswith("demo:") for b in job["businesses"]):
        raise HTTPException(400, "Demo replies are only for demo jobs.")
    canned = [
        "Hi! We can come tomorrow at 10:00. Leak repair is €85 call-out included, parts extra if needed.",
        "Hello, price would be 120-150 EUR including parts and labour. Earliest is Thursday 16:00.",
        "Sorry, we are fully booked this week.",
        "We can do it today 18:30, €95 flat, includes VAT.",
        "Send photos please. Usually 70€ + parts. Available Friday morning 9am.",
    ]
    for b, t in zip(job["businesses"], canned, strict=False):
        S.put(
            "replies",
            (
                core.new_id(),
                jid,
                b["id"],
                t,
                json.dumps(core.parse_reply(t)),
                time.time() + random.random(),
            ),
        )
    return view(jid)


@app.post("/api/jobs/{jid}/book/{biz}")
def book(jid: str, biz: str):
    job = load(jid)
    b = next((x for x in job["businesses"] if x["id"] == biz), None)
    if not b:
        raise HTTPException(404)
    rep = next((r for r in reversed(view(jid)["replies"]) if r["biz"] == biz), None)
    slot = (
        (rep["parsed"]["slots"] or ["the time you offered"])[0] if rep else "the time you offered"
    )
    ch = "email" if b.get("email") else "sms"
    body = (
        f"Hello {b['name']},\n\nThank you for the quote. I'd like to book you for: {job['title']} ({job['area']}), {slot}.\n"
        f"Please confirm the time and the final price.\n\nThank you"
    )
    m = {
        "to": b.get("email") or b.get("phone"),
        "subject": f"Booking: {job['title']}",
        "body": body,
        "booking": True,
    }
    S.put("msgs", (core.new_id(), jid, biz, ch, json.dumps(m), "draft", time.time()))
    return view(jid)


if __name__ == "__main__":
    print("Legwork → http://127.0.0.1:8115")
    uvicorn.run(
        app, host="127.0.0.1", port=int(os.environ.get("LEGWORK_PORT", "8115")), log_level="warning"
    )
