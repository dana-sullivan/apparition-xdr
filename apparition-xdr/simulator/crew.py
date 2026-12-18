"""Concurrent persona agents. They only talk to the base URL the caller already checked."""

import http.cookiejar
import json
import random
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from apparition.permissions import has_capability
from apparition.personas import PERSONAS

_print_lock = threading.Lock()


def _log(line: str) -> None:
    with _print_lock:
        print(line, flush=True)


def _open(opener, base, method, path, *, body=None, form=None, token=None, api_key=None, user_agent, source_ip, ui=False):
    headers = {
        "Accept": "application/json",
        "User-Agent": user_agent,
        "X-Apparition-Client-Ip": source_ip,
    }
    data = None
    if ui:
        headers["X-Apparition-Source"] = "ui"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if api_key:
        headers["X-API-Key"] = api_key
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with opener.open(request, timeout=15) as response:
            raw = response.read()
            content_type = response.headers.get("Content-Type", "")
            parsed = {}
            if raw and "json" in content_type:
                parsed = json.loads(raw.decode())
            return response.status, parsed
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw or "{}")
        except json.JSONDecodeError:
            parsed = {}
        return exc.code, parsed


def _bucket(status: int) -> str:
    if 200 <= status < 300:
        return "ok"
    if status == 403:
        return "denied"
    if status == 401:
        return "failed"
    return "other"


class _Session:
    def __init__(self, base: str, person, rng: random.Random):
        self.base = base
        self.person = person
        self.rng = rng
        jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        self.token = ""
        self.mode = "cookie"

    def call(self, method, path, body=None, *, force=None):
        mode = force or self.mode
        token = self.token if mode == "bearer" else None
        api_key = self.person.api_key if mode == "apikey" else None
        ui = mode == "cookie"
        return _open(
            self.opener,
            self.base,
            method,
            path,
            body=body,
            token=token,
            api_key=api_key,
            user_agent=self.person.user_agent,
            source_ip=self.person.source_ip,
            ui=ui,
        )

    def sign_in(self, stats: dict) -> None:
        if self.rng.random() < 0.35:
            status, _body = _open(
                self.opener,
                self.base,
                "POST",
                "/login",
                form={"username": self.person.username, "password": "wrong-password", "next": "/"},
                user_agent=self.person.user_agent,
                source_ip=self.person.source_ip,
                ui=True,
            )
            stats[_bucket(status)] += 1
            _log(f"{self.person.username} bad-login -> {status}")
        status, _body = _open(
            self.opener,
            self.base,
            "POST",
            "/login",
            form={"username": self.person.username, "password": self.person.password, "next": "/"},
            user_agent=self.person.user_agent,
            source_ip=self.person.source_ip,
            ui=True,
        )
        stats[_bucket(status)] += 1
        _log(f"{self.person.username} form-login -> {status}")
        status, body = _open(
            self.opener,
            self.base,
            "POST",
            "/api/v1/auth/login",
            body={"username": self.person.username, "password": self.person.password},
            user_agent=self.person.user_agent,
            source_ip=self.person.source_ip,
        )
        stats[_bucket(status)] += 1
        self.token = (body.get("data") or {}).get("token", "")
        _log(f"{self.person.username} api-login -> {status}")
        self.mode = self.rng.choice(["cookie", "apikey", "bearer"])

    def sign_out(self, stats: dict) -> None:
        if self.token and self.rng.random() < 0.5:
            status, _body = self.call("POST", "/api/v1/auth/logout", {}, force="bearer")
        else:
            status, _body = self.call("POST", "/logout", None, force="cookie")
        stats[_bucket(status)] += 1
        _log(f"{self.person.username} logout -> {status}")
        self.token = ""


def _ids(session: _Session, path: str):
    status, body = session.call("GET", path)
    rows = body.get("data") or []
    return status, [row.get("id") for row in rows if row.get("id")]


def _act(session: _Session, name: str) -> int:
    if name == "msp_book":
        return session.call("GET", "/api/v1/customers")[0]
    if name == "msp_tenant":
        status, body = session.call("GET", "/api/v1/customers")
        rows = body.get("data") or []
        if not rows:
            return status
        customer_id = session.rng.choice(rows)["customer_id"]
        return session.call("GET", f"/api/v1/customers/{customer_id}")[0]
    if name == "msp_dad":
        status, body = session.call("GET", "/api/v1/customers")
        rows = body.get("data") or []
        if not rows:
            return status
        customer_id = session.rng.choice(rows)["customer_id"]
        return session.call("GET", f"/api/v1/usage/daily?customer_id={customer_id}")[0]
    if name == "msp_outside":
        return session.call("GET", "/api/v1/customers/hartmoor")[0]
    if name == "list_alerts":
        return session.call("GET", "/api/v1/alerts?status=open")[0]
    if name == "list_hosts":
        return session.call("GET", "/api/v1/hosts")[0]
    if name == "dashboard":
        return session.call("GET", "/api/v1/dashboard")[0]
    if name == "people":
        return session.call("GET", "/api/v1/people")[0]
    if name == "telemetry":
        return session.call("GET", "/api/v1/telemetry?limit=5")[0]
    if name == "list_users":
        return session.call("GET", "/api/v1/users")[0]
    if name == "ack":
        status, ids = _ids(session, "/api/v1/alerts?status=open")
        if not ids:
            return status
        return session.call("POST", f"/api/v1/alerts/{session.rng.choice(ids)}/acknowledge", {})[0]
    if name == "escalate":
        status, ids = _ids(session, "/api/v1/alerts?status=open")
        if not ids:
            return status
        return session.call("POST", f"/api/v1/alerts/{session.rng.choice(ids)}/escalate", {"note": "Escalated in the simulation."})[0]
    if name == "close":
        status, ids = _ids(session, "/api/v1/alerts?status=open")
        if not ids:
            return status
        return session.call("POST", f"/api/v1/alerts/{session.rng.choice(ids)}/close", {"reason": "Closed in the simulation."})[0]
    if name == "isolate":
        status, body = session.call("GET", "/api/v1/hosts")
        hosts = [host for host in body.get("data") or [] if host.get("status") == "online"]
        if not hosts:
            return status
        host = session.rng.choice(hosts)
        return session.call("POST", f"/api/v1/hosts/{host['id']}/isolate", {})[0]
    if name == "scan":
        status, body = session.call("GET", "/api/v1/hosts")
        hosts = [host for host in body.get("data") or [] if host.get("status") != "offline"]
        if not hosts:
            return status
        host = session.rng.choice(hosts)
        return session.call("POST", f"/api/v1/hosts/{host['id']}/scan", {})[0]
    if name == "forensics":
        status, body = session.call("GET", "/api/v1/hosts")
        hosts = [host for host in body.get("data") or [] if host.get("status") != "offline"]
        if not hosts:
            return status
        host = session.rng.choice(hosts)
        return session.call("POST", f"/api/v1/hosts/{host['id']}/forensics", {})[0]
    if name == "note":
        status, ids = _ids(session, "/api/v1/incidents")
        if not ids:
            return status
        return session.call(
            "POST",
            f"/api/v1/incidents/{session.rng.choice(ids)}/notes",
            {"body": f"Note from {session.person.display_name}. Simulation only."},
        )[0]
    if name == "create_user":
        return session.call(
            "POST",
            "/api/v1/users",
            {
                "username": f"nope-{session.person.username[:8]}",
                "display_name": "Should be denied",
                "password": "NotAllowed!24",
                "role": "viewer",
            },
        )[0]
    return 404


def _catalog(role: str) -> tuple[list[str], list[str]]:
    if role == "msp_analyst":
        return ["msp_book", "msp_tenant", "msp_dad"], ["msp_outside"]
    allowed = ["list_alerts", "list_hosts", "dashboard", "people", "telemetry"]
    if has_capability(role, "alert.acknowledge"):
        allowed.append("ack")
    if has_capability(role, "alert.escalate"):
        allowed.append("escalate")
    if has_capability(role, "alert.close"):
        allowed.append("close")
    if has_capability(role, "host.contain"):
        allowed.append("isolate")
    if has_capability(role, "host.scan"):
        allowed.append("scan")
    if has_capability(role, "host.forensics"):
        allowed.append("forensics")
    if has_capability(role, "incident.note"):
        allowed.append("note")
    if has_capability(role, "users.write"):
        allowed.append("list_users")
    mistakes = []
    if not has_capability(role, "alert.acknowledge"):
        mistakes.append("ack")
    if not has_capability(role, "host.contain"):
        mistakes.append("isolate")
    if not has_capability(role, "users.write"):
        mistakes.append("create_user")
    return allowed, mistakes


def _worker(person, base: str, stop_at: float, interval: float, seed: int, results: dict) -> None:
    rng = random.Random(seed)
    stats = {"ok": 0, "denied": 0, "failed": 0, "other": 0}
    session = _Session(base, person, rng)
    allowed, mistakes = _catalog(person.role)
    try:
        session.sign_in(stats)
        steps = 0
        while time.monotonic() < stop_at:
            if steps and steps % 6 == 0 and rng.random() < 0.4:
                session.sign_out(stats)
                if time.monotonic() >= stop_at:
                    break
                session.sign_in(stats)
            name = rng.choice(mistakes) if mistakes and rng.random() < 0.18 else rng.choice(allowed)
            session.mode = rng.choice(["cookie", "apikey", "bearer"])
            status = _act(session, name)
            stats[_bucket(status)] += 1
            _log(f"{person.username} {name} -> {status}")
            steps += 1
            remaining = stop_at - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(interval * rng.uniform(0.75, 1.35), remaining))
    except Exception as exc:
        _log(f"{person.username} stopped ({exc.__class__.__name__})")
        stats["other"] += 1
    results[person.username] = stats


def run_personas(base: str, usernames: list[str] | None, duration: float, interval: float, max_seconds: float, seed: int) -> None:
    chosen = list(PERSONAS)
    if usernames:
        wanted = set(usernames)
        known = {person.username for person in PERSONAS}
        missing = sorted(wanted - known)
        if missing:
            raise ValueError(f"Unknown persona: {', '.join(missing)}")
        chosen = [person for person in PERSONAS if person.username in wanted]
    deadline = time.monotonic() + min(duration, max_seconds)
    results: dict[str, dict] = {}
    threads = []
    for index, person in enumerate(chosen):
        thread = threading.Thread(
            target=_worker,
            args=(person, base, deadline, interval, seed + index, results),
            name=f"persona-{person.username}",
            daemon=True,
        )
        threads.append(thread)
        thread.start()
    for thread in threads:
        remaining = deadline - time.monotonic() + 30
        thread.join(timeout=max(1, remaining))
    _log("persona summary")
    for person in chosen:
        stats = results.get(person.username, {})
        _log(
            f"  {person.username:16} {person.role:20} "
            f"ok={stats.get('ok', 0)} denied={stats.get('denied', 0)} "
            f"failed={stats.get('failed', 0)} other={stats.get('other', 0)}"
        )
