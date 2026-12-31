import json, os, secrets, sqlite3, time, hashlib
from datetime import date, timedelta
from typing import Literal
from fastapi import FastAPI, Request, Depends, Header, HTTPException as Err
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from fastapi.staticfiles import StaticFiles
from . import db
from .db import free_seats

HOLD = int(os.getenv("HOLD_SECONDS", "300"))
MAX_ACTIVE = int(os.getenv("MAX_ACTIVE", "3"))
RATE = int(os.getenv("RATE_LIMIT", "60"))
LOGIN_RATE = int(os.getenv("LOGIN_LIMIT", "8"))
db.init()
app = FastAPI(title="Rail Reservation API")
STATIC = os.path.join(os.path.dirname(__file__), "..", "static")
app.mount("/static", StaticFiles(directory=STATIC), name="static")

def limit(key, per_minute):
    """Stored in the database so the limit holds across worker processes."""
    with db.tx() as c:
        c.execute("DELETE FROM hits WHERE ts<?", (time.time()-60,))
        n = c.execute("SELECT COUNT(*) FROM hits WHERE k=?", (key,)).fetchone()[0]
        if n < per_minute: c.execute("INSERT INTO hits VALUES(?,?)", (key, time.time()))
    if n >= per_minute: raise Err(429, "Too many requests. Wait a minute.", {"Retry-After": "60"})

@app.exception_handler(sqlite3.Error)
def db_error(request, exc):
    return JSONResponse({"detail": "Temporary database error; nothing was saved. Retry."}, 503)

class Creds(BaseModel):
    email: str = Field(pattern=r"^\S+@\S+$", max_length=100)
    password: str = Field(min_length=8, max_length=100)
class Hold(BaseModel):
    train_id: int
    date: date
    cls: str
    source: str
    destination: str
    passengers: list[str] = Field(min_length=1, max_length=6)
    seats: list[int] | None = None
    waitlist: bool = False
class Pay(BaseModel):
    outcome: Literal["success", "fail", "timeout"] = "success"
class Train(BaseModel):
    number: str
    name: str
    stops: list[tuple[str, str]] = Field(min_length=2)
    coaches: dict[str, tuple[int, int]]

def user(authorization: str = Header("")):
    h = hashlib.sha256(authorization.removeprefix("Bearer ").encode()).hexdigest()
    c = db.connect()
    u = c.execute("SELECT id,role FROM users WHERE token=?", (h,)).fetchone()
    c.close()
    if not u: raise Err(401, "Log in first")
    return dict(u)
def admin(u=Depends(user)):
    if u["role"] != "admin": raise Err(403, "Admins only")
    return u

@app.post("/api/register", status_code=201)
def register(b: Creds, request: Request):
    limit(f"reg:{request.client.host}", RATE)
    try:
        with db.tx() as c:
            c.execute("INSERT INTO users(email,pw) VALUES(?,?)", (b.email.lower(), db.hash_pw(b.password)))
    except sqlite3.IntegrityError:
        raise Err(409, "Email already registered")
    return {"ok": True}

@app.post("/api/login")
def login(b: Creds):
    limit("login:" + b.email.lower(), LOGIN_RATE)
    token = secrets.token_urlsafe(32)
    with db.tx() as c:
        u = c.execute("SELECT * FROM users WHERE email=?", (b.email.lower(),)).fetchone()
        if not u or not secrets.compare_digest(db.hash_pw(b.password, u["pw"].split("$")[0]), u["pw"]):
            raise Err(401, "Wrong email or password")
        c.execute("UPDATE users SET token=? WHERE id=?", (hashlib.sha256(token.encode()).hexdigest(), u["id"]))
    return {"token": token, "role": u["role"]}

def segment(c, train, src, dst):
    s = {r["station"].lower(): r for r in c.execute("SELECT * FROM stops WHERE train_id=?", (train,))}
    a, z = s.get(src.lower()), s.get(dst.lower())
    return (a, z) if a and z and a["seq"] < z["seq"] else None

def check_date(d):
    if not date.today() <= d <= date.today() + timedelta(days=120):
        raise Err(422, "Date must be within the next 120 days")

@app.get("/api/stations")
def stations():
    with db.tx() as c:
        return [r[0] for r in c.execute("SELECT DISTINCT station FROM stops ORDER BY 1")]

@app.get("/api/search")
def search(source: str, destination: str, date: date):
    check_date(date)
    out = []
    with db.tx() as c:
        for t in c.execute("SELECT * FROM trains").fetchall():
            seg = segment(c, t["id"], source, destination)
            if not seg: continue
            a, z = seg
            classes = [{"cls": k["cls"], "fare": k["fare"],
                        "available": len(free_seats(c, t["id"], str(date), k["cls"], k["seats"], a["seq"], z["seq"]))}
                       for k in c.execute("SELECT * FROM coaches WHERE train_id=?", (t["id"],)).fetchall()]
            out.append({**dict(t), "departs": a["time"], "arrives": z["time"], "classes": classes})
    return out

def view(r):
    d = {k: r[k] for k in ("ref","train_id","date","cls","src","dst","status","amount","refund","expires_at","paid")}
    return {**d, "seats": json.loads(r["seats"]), "passengers": json.loads(r["passengers"])}

def own(c, ref, u):
    r = c.execute("SELECT * FROM bookings WHERE ref=?", (ref,)).fetchone()
    # 404 rather than 403, so other people's references cannot be probed
    if not r or (r["user_id"] != u["id"] and u["role"] != "admin"): raise Err(404, "Booking not found")
    return r

Key = Header(..., alias="Idempotency-Key", min_length=8, max_length=100)

@app.post("/api/bookings", status_code=201)
def hold(b: Hold, u=Depends(user), key: str = Key):
    limit(f"book:{u['id']}", RATE)
    check_date(b.date)
    req = b.model_dump_json()
    with db.tx() as c:
        old = c.execute("SELECT * FROM bookings WHERE user_id=? AND idem_key=?", (u["id"], key)).fetchone()
        if old:
            if old["request"] != req: raise Err(422, "Idempotency-Key reused with a different request")
            return view(old)
        active = c.execute("SELECT COUNT(*) FROM bookings WHERE user_id=? AND date>=? AND status IN('HELD','CONFIRMED','WAITLISTED')",
                           (u["id"], str(date.today()))).fetchone()[0]
        if active >= MAX_ACTIVE: raise Err(409, f"Limit of {MAX_ACTIVE} active bookings reached")
        seg = segment(c, b.train_id, b.source, b.destination)
        k = c.execute("SELECT * FROM coaches WHERE train_id=? AND cls=?", (b.train_id, b.cls)).fetchone()
        if not seg or not k: raise Err(404, "No such train, class or route")
        a, z, n = seg[0], seg[1], len(b.passengers)
        free = free_seats(c, b.train_id, str(b.date), b.cls, k["seats"], a["seq"], z["seq"])
        seats = b.seats if b.seats is not None else free[:n]
        status = "HELD"
        if b.waitlist and b.seats is None and len(free) < n and n <= k["seats"]:
            status, seats = "WAITLISTED", []
        elif len(seats) != n or len(set(seats)) != n or not set(seats) <= set(free):
            raise Err(409, "Requested seats are not available")
        ref = "PNR" + secrets.token_hex(5).upper()
        bid = c.execute("INSERT INTO bookings(ref,user_id,train_id,date,cls,src,dst,passengers,seats,amount,status,expires_at,idem_key,request,a,z)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (ref, u["id"], b.train_id, str(b.date), b.cls, a["station"], z["station"], json.dumps(b.passengers),
                         json.dumps(seats), k["fare"]*n, status, time.time()+HOLD, key, req, a["seq"], z["seq"])).lastrowid
        db.claim(c, bid, b.train_id, str(b.date), b.cls, seats, a["seq"], z["seq"])
        return view(own(c, ref, u))

@app.post("/api/bookings/{ref}/pay")
def pay(ref: str, b: Pay, u=Depends(user), key: str = Key):
    limit(f"pay:{u['id']}", RATE)
    with db.tx() as c:
        r = own(c, ref, u)
        prior = c.execute("SELECT outcome FROM payments WHERE booking_id=? AND idem_key=?", (r["id"], key)).fetchone()
        if prior:
            if prior["outcome"] == "fail": raise Err(402, "Payment declined")
            return view(r)  # replay: current state, never a second charge
        if r["status"] == "CONFIRMED" or r["paid"]: return view(r)
        if r["status"] not in ("HELD", "WAITLISTED"): raise Err(409, f"Booking is {r['status']}")
        if b.outcome == "timeout": raise Err(504, "Payment gateway timed out; retry with the same key")
        c.execute("INSERT INTO payments(booking_id,idem_key,outcome) VALUES(?,?,?)", (r["id"], key, b.outcome))
        if b.outcome == "success":
            c.execute("UPDATE bookings SET paid=1, status=CASE status WHEN 'HELD' THEN 'CONFIRMED' ELSE status END WHERE id=?", (r["id"],))
            db.promote(c)
        result = view(own(c, ref, u))
    if b.outcome == "fail": raise Err(402, "Payment declined")  # raised after commit so it is recorded
    return result

@app.post("/api/bookings/{ref}/cancel")
def cancel(ref: str, u=Depends(user)):
    with db.tx() as c:
        r = own(c, ref, u)
        if r["status"] == "CANCELLED": return view(r)
        if r["status"] == "EXPIRED": raise Err(409, "Hold already expired")
        if r["date"] < str(date.today()): raise Err(409, "Journey date has passed")
        days = (date.fromisoformat(r["date"]) - date.today()).days
        share = 0 if not r["paid"] else 100 if r["status"] == "WAITLISTED" else 90 if days >= 2 else 50
        c.execute("DELETE FROM claims WHERE booking_id=?", (r["id"],))
        c.execute("UPDATE bookings SET status='CANCELLED' WHERE id=?", (r["id"],))
        if share: db.refund(c, r["id"], r["amount"]*share//100)
        return view(own(c, ref, u))

@app.get("/api/bookings")
def history(u=Depends(user)):
    with db.tx() as c:
        return [view(r) for r in c.execute("SELECT * FROM bookings WHERE user_id=? ORDER BY id DESC", (u["id"],))]

@app.get("/api/admin/bookings")
def all_bookings(u=Depends(admin)):
    with db.tx() as c:
        return [view(r) for r in c.execute("SELECT * FROM bookings ORDER BY id DESC")]

@app.post("/api/admin/trains", status_code=201)
def add_train(b: Train, u=Depends(admin)):
    if any(s < 1 or f < 0 for s, f in b.coaches.values()): raise Err(422, "Invalid seats or fare")
    try:
        with db.tx() as c:
            t = c.execute("INSERT INTO trains(number,name) VALUES(?,?)", (b.number, b.name)).lastrowid
            c.executemany("INSERT INTO stops VALUES(?,?,?,?)", [(t,i,s,h) for i,(s,h) in enumerate(b.stops)])
            c.executemany("INSERT INTO coaches VALUES(?,?,?,?)", [(t,k,s,f) for k,(s,f) in b.coaches.items()])
    except sqlite3.IntegrityError:
        raise Err(409, "Duplicate train number or station")
    return {"id": t}

@app.get("/")
def home():
    return FileResponse(os.path.join(STATIC, "index.html"))
