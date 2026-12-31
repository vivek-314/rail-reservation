import sqlite3, time, hashlib, os, secrets, json
from datetime import date
from contextlib import contextmanager

DB = os.getenv("DB_PATH", "rail.db")
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, pw TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'passenger', token TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS trains(id INTEGER PRIMARY KEY, number TEXT UNIQUE NOT NULL, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS stops(train_id INTEGER REFERENCES trains, seq INTEGER, station TEXT, time TEXT,
  PRIMARY KEY(train_id,seq), UNIQUE(train_id,station));
CREATE TABLE IF NOT EXISTS coaches(train_id INTEGER REFERENCES trains, cls TEXT, seats INTEGER, fare INTEGER,
  PRIMARY KEY(train_id,cls));
CREATE TABLE IF NOT EXISTS bookings(id INTEGER PRIMARY KEY, ref TEXT UNIQUE NOT NULL, user_id INTEGER REFERENCES users,
  train_id INTEGER REFERENCES trains, date TEXT, cls TEXT, src TEXT, dst TEXT, passengers TEXT, seats TEXT,
  amount INTEGER, refund INTEGER DEFAULT 0, status TEXT CHECK(status IN('HELD','CONFIRMED','CANCELLED','EXPIRED','WAITLISTED')), paid INTEGER DEFAULT 0, a INTEGER, z INTEGER,
  expires_at REAL, idem_key TEXT, request TEXT, UNIQUE(user_id,idem_key));
-- One row per occupied seat per route segment. The primary key makes double booking impossible.
CREATE TABLE IF NOT EXISTS claims(train_id INTEGER, date TEXT, cls TEXT, seat INTEGER, seg INTEGER,
  booking_id INTEGER REFERENCES bookings, PRIMARY KEY(train_id,date,cls,seat,seg));
CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY, booking_id INTEGER REFERENCES bookings,
  idem_key TEXT, outcome TEXT, UNIQUE(booking_id,idem_key));
CREATE UNIQUE INDEX IF NOT EXISTS one_success ON payments(booking_id) WHERE outcome='success';
CREATE TABLE IF NOT EXISTS refunds(booking_id INTEGER PRIMARY KEY REFERENCES bookings, amount INTEGER, status TEXT, created REAL);
CREATE TABLE IF NOT EXISTS hits(k TEXT, ts REAL);
CREATE INDEX IF NOT EXISTS hits_k ON hits(k,ts);
"""

def free_seats(c, train, day, cls, total, a, z):
    used = {r[0] for r in c.execute("SELECT seat FROM claims WHERE train_id=? AND date=? AND cls=? AND seg>=? AND seg<?", (train, day, cls, a, z))}
    return [n for n in range(1, total+1) if n not in used]

def claim(c, bid, train, day, cls, seats, a, z):
    c.executemany("INSERT INTO claims VALUES(?,?,?,?,?,?)", [(train, day, cls, s, g, bid) for s in seats for g in range(a, z)])

def refund(c, bid, amount):
    c.execute("INSERT INTO refunds VALUES(?,?,'PROCESSED',?)", (bid, amount, time.time()))
    c.execute("UPDATE bookings SET refund=? WHERE id=?", (amount, bid))

def promote(c):
    """Give free seats to paid waitlisted bookings, oldest first."""
    today = str(date.today())
    for r in c.execute("SELECT * FROM bookings WHERE status='WAITLISTED' AND paid=1 ORDER BY id").fetchall():
        if r["date"] < today:  # never got a seat: full refund
            c.execute("UPDATE bookings SET status='CANCELLED' WHERE id=?", (r["id"],)); refund(c, r["id"], r["amount"]); continue
        total = c.execute("SELECT seats FROM coaches WHERE train_id=? AND cls=?", (r["train_id"], r["cls"])).fetchone()[0]
        n = len(json.loads(r["passengers"]))
        seats = free_seats(c, r["train_id"], r["date"], r["cls"], total, r["a"], r["z"])[:n]
        if len(seats) == n:
            claim(c, r["id"], r["train_id"], r["date"], r["cls"], seats, r["a"], r["z"])
            c.execute("UPDATE bookings SET status='CONFIRMED', seats=? WHERE id=?", (json.dumps(seats), r["id"]))

def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(8)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 100_000).hex()

def connect():
    c = sqlite3.connect(DB, timeout=30, isolation_level=None, check_same_thread=False)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    return c

@contextmanager
def tx():
    """Serialised write transaction: all or nothing, safe across processes. Expires old holds first."""
    c = connect()
    try:
        c.execute("BEGIN IMMEDIATE")
        now = time.time()
        c.execute("DELETE FROM claims WHERE booking_id IN (SELECT id FROM bookings WHERE status='HELD' AND expires_at<=?)", (now,))
        c.execute("UPDATE bookings SET status='EXPIRED' WHERE (status='HELD' OR (status='WAITLISTED' AND paid=0)) AND expires_at<=?", (now,))
        promote(c)
        yield c
        promote(c)
        c.execute("COMMIT")
    except BaseException:
        if c.in_transaction:
            c.execute("ROLLBACK")
        raise
    finally:
        c.close()

def init():
    c = connect()
    c.execute("PRAGMA journal_mode=WAL")
    c.executescript(SCHEMA)
    c.close()
    with tx() as c:
        pw = os.getenv("ADMIN_PASSWORD")
        if pw:
            c.execute("INSERT OR IGNORE INTO users(email,pw,role) VALUES('admin@rail.test',?,'admin')", (hash_pw(pw),))
        if not c.execute("SELECT 1 FROM trains").fetchone():
            for num, name, stops in [
                ("12901", "Gujarat Mail", [("Ahmedabad","22:00"),("Vadodara","00:10"),("Surat","02:05"),("Mumbai","06:30")]),
                ("12957", "Rajdhani Express", [("Ahmedabad","17:40"),("Jaipur","02:55"),("Delhi","07:30")])]:
                t = c.execute("INSERT INTO trains(number,name) VALUES(?,?)", (num, name)).lastrowid
                c.executemany("INSERT INTO stops VALUES(?,?,?,?)", [(t,i,s,h) for i,(s,h) in enumerate(stops)])
                c.executemany("INSERT INTO coaches VALUES(?,?,?,?)", [(t,"SL",40,400),(t,"3A",24,1100),(t,"2A",12,1600)])
