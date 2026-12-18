"""Sign in as the demo users and take a bounded number of simulated actions.

Default: 20 actions, 2 seconds apart, and never longer than 180 seconds.
It only talks to localhost unless --allow-remote is passed.
"""

import argparse
import json
import random
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from apparition.seed import DEMO_USERS
from simulator.crew import run_personas

DEFAULT_ACTIONS = 20
DEFAULT_INTERVAL = 2.0
DEFAULT_MAX_SECONDS = 180
MIN_INTERVAL = 0.2
MAX_ACTIONS = 2000
MAX_SECONDS = 3600
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


class SimulatorError(Exception):
    pass


def assert_local(base_url: str, allow_remote: bool) -> str:
    parts = urllib.parse.urlsplit(base_url)
    host = (parts.hostname or "").lower()
    if parts.scheme not in {"http", "https"} or not host:
        raise SimulatorError("--base-url must be an http or https URL")
    if host not in LOCAL_HOSTS and not allow_remote:
        raise SimulatorError(
            "The simulator only talks to localhost. Pass --allow-remote to use another host."
        )
    return base_url.rstrip("/")


def call(base: str, token: str | None, method: str, path: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(base + path, data=data, method=method)
    request.add_header("Accept", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            raw = response.read().decode("utf-8")
            return response.status, json.loads(raw or "{}")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            parsed = json.loads(raw or "{}")
        except json.JSONDecodeError:
            parsed = {"ok": False}
        return exc.code, parsed


def login(base: str, username: str, password: str) -> str:
    status, body = call(base, None, "POST", "/api/v1/auth/login", {"username": username, "password": password})
    if status != 200 or not body.get("ok"):
        raise SimulatorError(f"Login failed for {username}. Is Apparition running at {base}?")
    return body["data"]["token"]


def _choice(body, rng):
    rows = (body or {}).get("data") or []
    if not rows:
        return None
    return rng.choice(rows)


def act_list_alerts(base, token, rng):
    return call(base, token, "GET", "/api/v1/alerts?status=open")[0]


def act_list_hosts(base, token, rng):
    return call(base, token, "GET", "/api/v1/hosts")[0]


def act_list_incidents(base, token, rng):
    return call(base, token, "GET", "/api/v1/incidents")[0]


def act_dashboard(base, token, rng):
    return call(base, token, "GET", "/api/v1/dashboard")[0]


def act_telemetry(base, token, rng):
    return call(base, token, "GET", "/api/v1/telemetry?limit=5")[0]


def act_acknowledge(base, token, rng):
    status, body = call(base, token, "GET", "/api/v1/alerts?status=open")
    alert = _choice(body, rng)
    if alert is None:
        return status
    return call(base, token, "POST", f"/api/v1/alerts/{alert['id']}/acknowledge", {})[0]


def act_scan(base, token, rng):
    status, body = call(base, token, "GET", "/api/v1/hosts")
    hosts = [host for host in (body.get("data") or []) if host["status"] != "offline"]
    if not hosts:
        return status
    host = rng.choice(hosts)
    return call(base, token, "POST", f"/api/v1/hosts/{host['id']}/scan", {})[0]


def act_isolate_or_release(base, token, rng):
    status, body = call(base, token, "GET", "/api/v1/hosts")
    hosts = body.get("data") or []
    isolated = [host for host in hosts if host["status"] == "isolated"]
    online = [host for host in hosts if host["status"] == "online"]
    if isolated and (not online or rng.random() < 0.45):
        host = rng.choice(isolated)
        return call(base, token, "POST", f"/api/v1/hosts/{host['id']}/release", {})[0]
    if online:
        host = rng.choice(online)
        return call(base, token, "POST", f"/api/v1/hosts/{host['id']}/isolate", {})[0]
    return status


def act_note(base, token, rng):
    status, body = call(base, token, "GET", "/api/v1/incidents")
    incident = _choice(body, rng)
    if incident is None:
        return status
    return call(
        base,
        token,
        "POST",
        f"/api/v1/incidents/{incident['id']}/notes",
        {"body": "Simulator note. No live system was touched."},
    )[0]


def act_denied_acknowledge(base, token, rng):
    return call(base, token, "POST", "/api/v1/alerts/1/acknowledge", {})[0]


def act_list_users(base, token, rng):
    return call(base, token, "GET", "/api/v1/users")[0]


READS = [act_list_alerts, act_list_hosts, act_list_incidents, act_dashboard, act_telemetry]
ANALYST = READS + [act_acknowledge, act_scan, act_isolate_or_release, act_note]
VIEWER = READS + [act_denied_acknowledge, act_denied_acknowledge]
ADMIN = ANALYST + [act_list_users]
CATALOGS = {"viewer": VIEWER, "analyst": ANALYST, "admin": ADMIN}


def run(base: str, actions: int, interval: float, max_seconds: float, seed: int) -> None:
    tokens = {}
    roles = {}
    for person in DEMO_USERS:
        tokens[person.username] = login(base, person.username, person.password)
        roles[person.username] = person.role
    rng = random.Random(seed)
    names = [person.username for person in DEMO_USERS]
    weights = [3 if roles[name] == "viewer" else 5 if roles[name] == "analyst" else 2 for name in names]
    started = time.monotonic()
    done = 0
    for index in range(actions):
        if time.monotonic() - started > max_seconds:
            break
        username = rng.choices(names, weights=weights, k=1)[0]
        action = rng.choice(CATALOGS[roles[username]])
        status = action(base, tokens[username], rng)
        print(f"{username} {action.__name__} -> {status}")
        done += 1
        if index < actions - 1 and time.monotonic() - started <= max_seconds:
            time.sleep(interval)
    elapsed = time.monotonic() - started
    print(f"simulator finished: {done} actions in {elapsed:.1f}s")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a short burst of Apparition telemetry and then exit.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8741")
    parser.add_argument("--actions", type=int, default=DEFAULT_ACTIONS)
    parser.add_argument("--interval", type=float, default=DEFAULT_INTERVAL)
    parser.add_argument("--max-seconds", type=float, default=DEFAULT_MAX_SECONDS)
    parser.add_argument(
        "--personas",
        nargs="*",
        default=None,
        help="Run every seeded persona concurrently. Optionally list usernames.",
    )
    parser.add_argument("--duration", type=float, default=45, help="Persona mode length in seconds.")
    parser.add_argument("--persona-interval", type=float, default=2.0, help="Seconds between actions for each persona.")
    parser.add_argument("--seed", type=int, default=24)
    parser.add_argument("--allow-remote", action="store_true")
    args = parser.parse_args(argv)
    try:
        if not 1 <= args.max_seconds <= MAX_SECONDS:
            raise SimulatorError(f"--max-seconds must be between 1 and {MAX_SECONDS}")
        base = assert_local(args.base_url, args.allow_remote)
        if args.personas is not None:
            if not 5 <= args.duration <= MAX_SECONDS:
                raise SimulatorError(f"--duration must be between 5 and {MAX_SECONDS} seconds")
            if not MIN_INTERVAL <= args.persona_interval <= 60:
                raise SimulatorError("--persona-interval must be between 0.2 and 60 seconds")
            try:
                run_personas(base, args.personas, args.duration, args.persona_interval, args.max_seconds, args.seed)
            except ValueError as exc:
                raise SimulatorError(str(exc)) from exc
        else:
            if not 1 <= args.actions <= MAX_ACTIONS:
                raise SimulatorError(f"--actions must be between 1 and {MAX_ACTIONS}")
            if not MIN_INTERVAL <= args.interval <= 60:
                raise SimulatorError("--interval must be between 0.2 and 60 seconds")
            run(base, args.actions, args.interval, args.max_seconds, args.seed)
    except SimulatorError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except urllib.error.URLError as exc:
        print(f"error: could not reach the console ({exc.reason})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
