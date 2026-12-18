"""Legwork: turn one job description into quote requests to local businesses, collect the replies, compare, book.

Nothing is sent without an explicit approval for that message. Email goes out through your own SMTP account,
SMS through your own Twilio account; with neither configured, Legwork runs in draft mode.
"""

import email.utils
import json
import os
import re
import smtplib
import sqlite3
import threading
import urllib.parse
import urllib.request
import uuid
from email.message import EmailMessage

OSM = {  # job category -> OpenStreetMap tags
    "plumber": [("craft", "plumber")],
    "electrician": [("craft", "electrician")],
    "painter": [("craft", "painter")],
    "carpenter": [("craft", "carpenter")],
    "locksmith": [("craft", "locksmith"), ("shop", "locksmith")],
    "roofer": [("craft", "roofer")],
    "hvac": [("craft", "hvac")],
    "cleaning": [("office", "company"), ("shop", "dry_cleaning")],
    "movers": [("office", "moving_company")],
    "mechanic": [("shop", "car_repair")],
    "photographer": [("craft", "photographer")],
    "caterer": [("craft", "caterer")],
    "gardener": [("craft", "gardener")],
    "tiler": [("craft", "tiler")],
    "glazier": [("craft", "glaziery")],
}
KEYWORDS = {
    "leak": "plumber",
    "pipe": "plumber",
    "boiler": "plumber",
    "toilet": "plumber",
    "socket": "electrician",
    "wiring": "electrician",
    "paint": "painter",
    "wall": "painter",
    "door": "carpenter",
    "cabinet": "carpenter",
    "lock": "locksmith",
    "roof": "roofer",
    "air condition": "hvac",
    "a/c": "hvac",
    "heat pump": "hvac",
    "clean": "cleaning",
    "move": "movers",
    "moving": "movers",
    "car": "mechanic",
    "brake": "mechanic",
    "photo": "photographer",
    "cater": "caterer",
    "garden": "gardener",
    "tile": "tiler",
    "window": "glazier",
}


def classify(text):
    """Map a free-text job description to a business category."""
    t = text.lower()
    return next((v for k, v in KEYWORDS.items() if k in t), "plumber")


def find_businesses(category, lat, lon, radius_m=8000, limit=12):
    """OpenStreetMap via Overpass: businesses that publish a phone, email or website."""
    tags = OSM.get(category, [("craft", category)])
    q = (
        "[out:json][timeout:25];("
        + "".join(f'nwr["{k}"="{v}"](around:{radius_m},{lat},{lon});' for k, v in tags)
        + ");out center tags 60;"
    )
    req = urllib.request.Request(
        os.environ.get("OVERPASS_URL", "https://overpass-api.de/api/interpreter"),
        urllib.parse.urlencode({"data": q}).encode(),
        {"User-Agent": "legwork/1.0"},
    )
    els = json.loads(urllib.request.urlopen(req, timeout=40).read())["elements"]
    out = []
    for e in els:
        t = e.get("tags", {})
        c = e.get("center", e)
        b = {
            "id": f"osm:{e['type']}/{e['id']}",
            "name": t.get("name"),
            "phone": t.get("phone") or t.get("contact:phone"),
            "email": t.get("email") or t.get("contact:email"),
            "website": t.get("website") or t.get("contact:website"),
            "address": " ".join(
                filter(None, [t.get("addr:street"), t.get("addr:housenumber"), t.get("addr:city")])
            ),
            "lat": c.get("lat"),
            "lon": c.get("lon"),
            "hours": t.get("opening_hours"),
            "source": "OpenStreetMap",
        }
        if b["name"] and (b["phone"] or b["email"]):
            out.append(b)
    return out[:limit]


def draft(job, biz, channel, sender):
    """Write a quote request for one business on the given channel."""
    when = job.get("when") or "the next few days"
    if channel == "email":
        return {
            "subject": f"Quote request: {job['title']} ({job['area']})",
            "body": f"""Hello {biz["name"]},

I'm looking for a {job["category"]} for the following job:

{job["description"]}

Location: {job["area"]}
Timing: {when}
{("Budget: around " + job["budget"]) if job.get("budget") else ""}

Could you reply with:
1. A price or price range (and whether it includes parts and call-out)
2. Your earliest available date and time
3. Anything you need to know first (photos, measurements)

Thank you,
{sender.get("name") or ""}
{sender.get("phone") or ""}""".replace("\n\n\n", "\n\n"),
        }
    if channel == "sms":
        return {
            "body": f"Hi {biz['name']}, {sender.get('name') or 'a customer'} here. Need a {job['category']} in {job['area']}: {job['description'][:140]}. "
            f"Timing: {when}. Could you text back a price and your earliest slot? Thanks"
        }
    return {
        "body": f"""CALL SCRIPT · {biz["name"]} · {biz.get("phone") or ""}
1. "Hi, I'm calling about a {job["category"]} job in {job["area"]}."
2. Describe: {job["description"]}
3. Ask: rough price? includes parts and call-out? earliest slot {when}?
4. Write the answer in Legwork (Log reply) so it lands in the comparison."""
    }


PRICE = re.compile(
    r"(?:€|eur|euro|\$|usd|£)\s?(\d{1,5}(?:[.,]\d{2})?)|(\d{1,5}(?:[.,]\d{2})?)\s?(?:€|eur|euros?|\$|usd|£)",
    re.I,
)
DATE = re.compile(
    r"\b(today|tomorrow|tonight|mon(day)?|tue(sday)?|wed(nesday)?|thu(rsday)?|fri(day)?|sat(urday)?|sun(day)?|\d{1,2}[/.]\d{1,2}|\d{1,2}(:\d{2})?\s?(am|pm)|\d{1,2}:\d{2})\b",
    re.I,
)


RANGE = re.compile(r"(\d{1,5})\s?(?:-|–|to)\s?(\d{1,5})\s?(?:€|eur|euros?|\$|usd|£)", re.I)


def parse_reply(text):
    """Extract price, availability and conditions from a business's reply."""
    prices = [float((a or b).replace(",", ".")) for a, b in PRICE.findall(text)]
    for a, b in RANGE.findall(text):
        prices += [float(a), float(b)]
    lo, hi = (min(prices), max(prices)) if prices else (None, None)
    slots = [m.group(0) for m in DATE.finditer(text)][:4]
    decline = bool(
        re.search(
            r"\b(can't|cannot|not available|fully booked|don't do|no capacity|sorry)\b", text, re.I
        )
    )
    includes = [
        w
        for w in ("parts", "materials", "call-out", "callout", "vat", "labour", "labor")
        if w in text.lower()
    ]
    return {
        "price_low": lo,
        "price_high": hi,
        "slots": slots,
        "declined": decline,
        "includes": includes,
    }


class Store:
    """SQLite storage for jobs, contacted businesses and replies."""

    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        self.db.executescript("""create table if not exists jobs(id text primary key, data text, at real);
            create table if not exists msgs(id text primary key, job text, biz text, channel text, data text, status text, at real);
            create table if not exists replies(id text primary key, job text, biz text, text text, parsed text, at real);""")

    def put(self, table, row):
        with self.lock:
            self.db.execute(
                f"insert or replace into {table} values({','.join('?' * len(row))})", row
            )
            self.db.commit()

    def rows(self, sql, *a):
        return self.db.execute(sql, a).fetchall()


def send_email(to, subject, body, cfg):
    """Send an email through the configured SMTP server."""
    m = EmailMessage()
    m["From"] = cfg["from"]
    m["To"] = to
    m["Subject"] = subject
    m["Message-ID"] = email.utils.make_msgid()
    m.set_content(body)
    with smtplib.SMTP(cfg["host"], int(cfg.get("port", 587)), timeout=30) as s:
        s.starttls()
        s.login(cfg["user"], cfg["password"])
        s.send_message(m)
    return m["Message-ID"]


def send_sms(to, body, cfg):
    """Send an SMS through the configured Twilio account."""
    url = f"https://api.twilio.com/2010-04-01/Accounts/{cfg['sid']}/Messages.json"
    data = urllib.parse.urlencode({"To": to, "From": cfg["from"], "Body": body}).encode()
    req = urllib.request.Request(url, data)
    import base64

    req.add_header(
        "Authorization",
        "Basic " + base64.b64encode(f"{cfg['sid']}:{cfg['token']}".encode()).decode(),
    )
    return json.loads(urllib.request.urlopen(req, timeout=30).read())["sid"]


def config():
    """Sending is enabled only when the matching environment variables are present."""
    smtp = {
        k: os.environ.get("LEGWORK_SMTP_" + k.upper())
        for k in ("host", "port", "user", "password", "from")
    }
    tw = {k: os.environ.get("LEGWORK_TWILIO_" + k.upper()) for k in ("sid", "token", "from")}
    return {
        "email": smtp
        if smtp["host"] and smtp["user"] and smtp["password"] and smtp["from"]
        else None,
        "sms": tw if all(tw.values()) else None,
    }


def new_id():
    """Return a short random identifier."""
    return uuid.uuid4().hex[:10]


def geocode(area):
    """Resolve a place name to latitude and longitude."""
    url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
        {"q": area, "format": "jsonv2", "limit": 1}
    )
    r = json.loads(
        urllib.request.urlopen(
            urllib.request.Request(url, headers={"User-Agent": "legwork/1.0"}), timeout=20
        ).read()
    )
    if not r:
        raise ValueError(f"Could not find '{area}' on the map.")
    return float(r[0]["lat"]), float(r[0]["lon"])


def compare(bizs, replies):
    """Best first: answered with a price, cheapest, then earliest slot mentioned."""
    by = {b["id"]: b for b in bizs}
    rows = []
    for r in replies:
        p = r["parsed"]
        b = by.get(r["biz"], {})
        rows.append(
            {
                "biz": r["biz"],
                "name": b.get("name"),
                "price_low": p["price_low"],
                "price_high": p["price_high"],
                "slots": p["slots"],
                "declined": p["declined"],
                "includes": p["includes"],
                "text": r["text"],
            }
        )
    rows.sort(
        key=lambda x: (x["declined"], x["price_low"] is None, x["price_low"] or 0, -len(x["slots"]))
    )
    if rows and not rows[0]["declined"] and rows[0]["price_low"] is not None:
        rows[0]["best"] = True
    return rows
