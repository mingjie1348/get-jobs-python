"""HTTP smoke test for GitHub Actions (stdlib only, no external network calls).

Expects `python serve.py` to be running; it does not start anything itself.
Usage: python .github/scripts/smoke.py [base_url]
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:9527").rstrip("/")
PLATFORMS = ("boss", "liepin", "51job", "zhilian")
checked = 0


def expect(cond, msg: str):
    if not cond:
        raise AssertionError(msg)


def fetch(path: str, timeout: float = 5.0):
    req = urllib.request.Request(BASE + path, headers={"User-Agent": "getjobs-smoke/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.headers.get("content-type", ""), r.read()


def wait_ready(seconds: float = 30.0):
    started = time.time()
    last = ""
    while time.time() - started < seconds:
        try:
            status, _, body = fetch("/api/health", 2.0)
            if status == 200 and json.loads(body).get("status") == "UP":
                print("server ready in %.1fs" % (time.time() - started))
                return
            last = "unexpected health payload"
        except Exception as e:  # noqa: BLE001 - server still starting
            last = str(e)
        time.sleep(0.4)
    raise AssertionError("server did not become ready: %s" % last)


def check_json(path: str, validator=None):
    global checked
    status, ctype, body = fetch(path)
    expect(status == 200, "%s -> HTTP %s" % (path, status))
    expect("json" in ctype, "%s -> content-type %s" % (path, ctype))
    data = json.loads(body)
    if validator:
        validator(data)
    checked += 1
    print("  ok  %s" % path)
    return data


def check_html(path: str, needle: str | None = None):
    global checked
    status, _, body = fetch(path)
    expect(status == 200, "%s -> HTTP %s" % (path, status))
    text = body.decode("utf-8", "replace")
    expect(needle is None or needle in text, "%s missing %r" % (path, needle))
    checked += 1
    print("  ok  %s" % path)


def main() -> int:
    wait_ready()

    check_json("/api/health", lambda d: expect(d.get("status") == "UP", "health not UP"))
    check_json("/api/version", lambda d: expect(d.get("implementation") == "python", "not python impl"))
    check_json("/api/config/health",
               lambda d: expect(d.get("success") and d["data"]["database"], "database not available"))
    check_json("/api/playwright/status",
               lambda d: expect(d.get("success") and "browser" in d["data"], "bad playwright status"))

    for p in PLATFORMS:
        check_json("/api/%s/status" % p, lambda d: expect(d.get("success"), "bad status"))
        check_json("/api/%s/stats" % p,
                   lambda d: expect(d.get("success") and "total" in d["data"], "bad stats"))
        check_json("/api/%s/login-status" % p, lambda d: expect(d.get("success"), "bad login status"))
    check_json("/api/boss/qr-login", lambda d: expect(d.get("success"), "bad boss qr state"))
    check_json("/api/zhilian/qr-login", lambda d: expect(d.get("success"), "bad zhilian qr state"))

    schema = check_json("/openapi.json")
    expect(len(schema.get("paths", {})) >= 60, "expected 60+ API paths")
    print("  ok  /openapi.json (%d paths)" % len(schema["paths"]))

    for path, needle in (("/", "Get Jobs"), ("/boss/", None), ("/zhilian/", None),
                         ("/env-config/", None), ("/ai-config/", None),
                         ("/boss/analysis/", None)):
        check_html(path, needle)
    check_html("/static/app.css")
    check_html("/static/app.js")

    print("\nsmoke OK: %d endpoints checked on %s" % (checked, BASE))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (AssertionError, urllib.error.URLError, ValueError) as e:
        print("SMOKE FAILED: %s" % e, file=sys.stderr)
        sys.exit(1)
