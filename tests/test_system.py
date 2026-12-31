"""Black-box tests against a real server with 4 worker processes."""
import os, socket, sqlite3, subprocess, sys, time, uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import httpx, pytest

DAY = str(date.today() + timedelta(days=5))

@pytest.fixture(scope="module")
def srv(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("d") / "t.db")
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
    env = {**os.environ, "DB_PATH": path, "HOLD_SECONDS": "3", "ADMIN_PASSWORD": "admin-pass-123",
           "RATE_LIMIT": "1000", "LOGIN_LIMIT": "5", "MAX_ACTIVE": "3"}
    subprocess.run([sys.executable, "-c", "from app import db; db.init()"], env=env, check=True)
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port), "--workers", "4", "--log-level", "warning"], env=env)
    c = httpx.Client(base_url=f"http://127.0.0.1:{port}/api/", timeout=60)
    for _ in range(100):
        try: c.get("bookings"); break
        except httpx.TransportError: time.sleep(.1)
    yield c, path
    p.terminate(); p.wait()

def login(c, email=None, pw="password-123"):
    email = email or f"{uuid.uuid4().hex}@t.in"
    c.post("register", json={"email": email, "password": pw})
    return {"Authorization": "Bearer " + c.post("login", json={"email": email, "password": pw}).json()["token"]}
def k(h, key=None): return {**h, "Idempotency-Key": key or uuid.uuid4().hex}
def body(cls="3A", seats=(1,), day=DAY, src="Ahmedabad", dst="Mumbai"):
    return dict(train_id=1, date=day, cls=cls, source=src, destination=dst, passengers=["A"]*len(seats), seats=list(seats))
def avail(c, cls):
    r = c.get("search", params=dict(source="Ahmedabad", destination="Mumbai", date=DAY)).json()
    return next(x["available"] for x in r[0]["classes"] if x["cls"] == cls)

def test_concurrent_same_seat(srv):
    c, path = srv
    users = [login(c) for _ in range(20)]
    with ThreadPoolExecutor(50) as ex:
        codes = list(ex.map(lambda i: c.post("bookings", json=body(), headers=k(users[i % 20])).status_code, range(100)))
    print(f"\n100 concurrent attempts on one seat: 201={codes.count(201)} 409={codes.count(409)}")
    assert codes.count(201) == 1 and codes.count(409) == 99
    assert sqlite3.connect(path).execute("SELECT COUNT(*) FROM claims WHERE cls='3A' AND seat=1").fetchone()[0] == 3

def test_segments_share_seat_only_without_overlap(srv):
    c, _ = srv; h = login(c)
    go = lambda s, d: c.post("bookings", json=body("2A", (1,), src=s, dst=d), headers=k(h)).status_code
    assert [go("Ahmedabad","Surat"), go("Surat","Mumbai"), go("Vadodara","Mumbai")] == [201, 201, 409]

def test_hold_expiry(srv):
    c, _ = srv; h = login(c)
    ref = c.post("bookings", json=body("SL"), headers=k(h)).json()["ref"]
    assert avail(c, "SL") == 39
    time.sleep(3.2)
    assert avail(c, "SL") == 40
    assert c.post(f"bookings/{ref}/pay", json={}, headers=k(h)).status_code == 409
    assert c.get("bookings", headers=h).json()[0]["status"] == "EXPIRED"

def test_duplicate_hold_and_confirm(srv):
    c, path = srv; h = login(c); hk = k(h)
    with ThreadPoolExecutor(10) as ex:
        holds = list(ex.map(lambda _: c.post("bookings", json=body("SL",(2,)), headers=hk), range(10)))
    assert {r.status_code for r in holds} == {201} and len({r.json()["ref"] for r in holds}) == 1
    ref, pk = holds[0].json()["ref"], k(h)
    with ThreadPoolExecutor(20) as ex:
        pays = list(ex.map(lambda i: c.post(f"bookings/{ref}/pay", json={}, headers=pk if i % 2 else k(h)), range(20)))
    assert all(r.status_code == 200 and r.json()["status"] == "CONFIRMED" for r in pays)
    n = sqlite3.connect(path).execute("SELECT COUNT(*) FROM payments p JOIN bookings b ON b.id=p.booking_id WHERE ref=?", (ref,)).fetchone()[0]
    print(f"\n20 concurrent confirmations: {n} payment row")
    assert n == 1
    assert c.post("bookings", json=body("SL",(3,)), headers=hk).status_code == 422

def test_failure_timeout_and_interrupted_write(srv):
    c, path = srv; h = login(c)
    ref = c.post("bookings", json=body("SL",(4,)), headers=k(h)).json()["ref"]
    url = f"bookings/{ref}/pay"; fk, tk = k(h), k(h)
    assert [c.post(url, json={"outcome":"fail"}, headers=fk).status_code for _ in range(2)] == [402, 402]
    assert c.post(url, json={"outcome":"timeout"}, headers=tk).status_code == 504
    d = sqlite3.connect(path)
    # Break the transaction after the payment row is written but before commit
    d.execute("CREATE TRIGGER boom BEFORE UPDATE ON bookings WHEN NEW.status='CONFIRMED' BEGIN SELECT RAISE(ABORT,'crash'); END"); d.commit()
    assert c.post(url, json={}, headers=tk).status_code == 503
    assert d.execute("SELECT COUNT(*) FROM payments WHERE outcome='success' AND booking_id=(SELECT id FROM bookings WHERE ref=?)", (ref,)).fetchone()[0] == 0
    d.execute("DROP TRIGGER boom"); d.commit()
    assert c.post(url, json={}, headers=tk).json()["status"] == "CONFIRMED"

def test_cancellation_releases_inventory_once(srv):
    c, _ = srv; h = login(c); before = avail(c, "SL")
    ref = c.post("bookings", json=body("SL",(10,11)), headers=k(h)).json()["ref"]
    c.post(f"bookings/{ref}/pay", json={}, headers=k(h))
    assert avail(c, "SL") == before - 2
    with ThreadPoolExecutor(10) as ex:
        rs = list(ex.map(lambda _: c.post(f"bookings/{ref}/cancel", headers=h).json(), range(10)))
    assert {(r["status"], r["refund"]) for r in rs} == {("CANCELLED", 720)}
    assert avail(c, "SL") == before
    assert c.post("bookings", json=body("SL",(10,)), headers=k(h)).status_code == 201

def test_authorization(srv):
    c, _ = srv; a, b = login(c), login(c)
    ref = c.post("bookings", json=body("SL",(20,)), headers=k(a)).json()["ref"]
    assert c.get("bookings").status_code == 401
    assert c.post(f"bookings/{ref}/pay", json={}, headers=k(b)).status_code == 404
    assert c.post(f"bookings/{ref}/cancel", headers=b).status_code == 404
    assert c.get("bookings", headers=b).json() == []
    assert c.get("admin/bookings", headers=a).status_code == 403
    adm = login(c, "admin@rail.test", "admin-pass-123")
    assert c.get("admin/bookings", headers=adm).status_code == 200

def test_waitlist_auto_confirms_and_refunds(srv):
    c, _ = srv; a, b = login(c), login(c); day = str(date.today() + timedelta(days=9))
    full = [c.post("bookings", json=body("2A", range(s, s+6), day), headers=k(a)).json()["ref"] for s in (1, 7)]
    for r in full: c.post(f"bookings/{r}/pay", json={}, headers=k(a))
    w = c.post("bookings", json={**body("2A", (1,), day), "seats": None, "waitlist": True}, headers=k(b)).json()
    assert w["status"] == "WAITLISTED"
    assert c.post(f"bookings/{w['ref']}/pay", json={}, headers=k(b)).json()["status"] == "WAITLISTED"
    assert c.post(f"bookings/{full[0]}/cancel", headers=a).json()["refund"] == 8640
    got = c.get("bookings", headers=b).json()[0]
    assert got["status"] == "CONFIRMED" and len(got["seats"]) == 1

def test_booking_limit_and_rate_limit(srv):
    c, _ = srv; h = login(c); day = str(date.today() + timedelta(days=11))
    codes = [c.post("bookings", json=body("SL", (n,), day), headers=k(h)).status_code for n in range(1, 5)]
    assert codes == [201, 201, 201, 409]
    bad = [c.post("login", json={"email": "x@t.in", "password": "wrong-pass"}).status_code for _ in range(7)]
    assert bad == [401]*5 + [429]*2
