"""In-process task scheduler and SSE event bus.

The four platform workers run on daemon threads driving a headless Chromium.
When the browser is genuinely unavailable the worker stays in a transparent
"waiting_browser" state instead of pretending to deliver jobs.
"""
from __future__ import annotations

import asyncio
import json
import queue
import threading
import time
from datetime import datetime

from . import db

PLATFORMS = db.PLATFORMS

SEARCH_URLS = {
    "boss": "https://www.zhipin.com/web/geek/job?query={keyword}&city={city}",
    "liepin": "https://www.liepin.com/zhaopin/?key={keyword}&dqs={city}",
    "51job": "https://we.51job.com/pc/search?keyword={keyword}&jobArea={city}",
    "zhilian": "https://sou.zhaopin.com/?kw={keyword}&cityId={city}",
}

JOB_SELECTORS = {
    "boss": "li.job-card-box, div.job-card-box, li.job-card-wrapper, div.job-card-wrapper",
    "liepin": "[class*=jobCardPcContainer], div.job-card-pc-container, div.job-list-box__item, li.job-card",
    "51job": "div.joblist-item, div.job-item, div.j_joblist div.e",
    "zhilian": "div.joblist-box__item, a.jobinfo__name, div.joblist-box-item",
}


def _new_state():
    return {
        "running": False,
        "status": "idle",
        "message": "未启动",
        "started_at": None,
        "scanned": 0,
        "delivered": 0,
        "last_event": None,
    }


_state = {p: _new_state() for p in PLATFORMS}
_lock = threading.Lock()
_threads: dict[str, threading.Thread] = {}
_stop_flags: dict[str, threading.Event] = {}
_subscribers: set[queue.Queue] = set()
_sub_lock = threading.Lock()


def state(platform: str | None = None):
    with _lock:
        if platform:
            return dict(_state[platform])
        return {p: dict(v) for p, v in _state.items()}


def _set(platform: str, **kw):
    with _lock:
        _state[platform].update(kw)
        _state[platform]["last_event"] = datetime.now().isoformat(timespec="seconds")


def publish(event: str, payload: dict):
    msg = {"event": event, "data": payload, "ts": datetime.now().isoformat(timespec="seconds")}
    with _sub_lock:
        targets = list(_subscribers)
    for q in targets:
        try:
            q.put_nowait(msg)
        except queue.Full:
            pass
    return msg


def subscribe():
    q = queue.Queue(maxsize=200)
    with _sub_lock:
        _subscribers.add(q)
    return q


def unsubscribe(q):
    with _sub_lock:
        _subscribers.discard(q)


async def event_stream(platform: str | None = None):
    """Async generator used by StreamingResponse."""
    q = subscribe()
    try:
        yield "event: status\ndata: %s\n\n" % json.dumps(state(platform), ensure_ascii=False)
        while True:
            try:
                msg = q.get_nowait()
            except queue.Empty:
                await asyncio.sleep(0.5)
                continue
            if platform and msg["data"].get("platform") not in (None, platform):
                continue
            yield "event: %s\ndata: %s\n\n" % (
                msg["event"], json.dumps(msg["data"], ensure_ascii=False))
    finally:
        unsubscribe(q)


def browser_status():
    from .worker import browser_ready, has_profile, profile_dir  # local import
    try:
        import playwright  # noqa: F401
        installed = True
    except ImportError:
        installed = False
    ready, exe, reason = browser_ready()
    profiles = {p: has_profile(p) for p in PLATFORMS}
    return {
        "playwright_installed": installed,
        "chrome_available": ready,
        "executable": exe,
        "headless": True,
        "engine": "playwright-python / bundled chromium",
        "verification_profiles": profiles,
        "profile_root": profile_dir("boss").rsplit("/", 1)[0],
        "message": ("Chromium 就绪，可执行四平台自动化" if ready
                    else ("浏览器未就绪：%s" % reason)),
    }


def _worker(platform: str, flag: threading.Event):
    cfg = db.config_row(db.CONFIG_TABLES[platform]) or {}
    keyword = ""
    try:
        kws = json.loads(cfg.get("keywords") or "[]")
        keyword = kws[0] if kws else ""
    except (ValueError, TypeError):
        keyword = str(cfg.get("keywords") or "")
    city = cfg.get("city_code") or cfg.get("city") or cfg.get("job_area") or ""
    if isinstance(city, str) and city.startswith("["):
        try:
            city = json.loads(city)[0]
        except ValueError:
            pass

    _set(platform, status="starting", message="任务已启动，正在检查浏览器环境")
    publish("status", {"platform": platform, **state(platform)})

    try:
        from .worker import run_worker
        run_worker(platform, flag, lambda **kw: (_set(platform, **kw),
                   publish("progress", {"platform": platform, **state(platform)})))
    except Exception as exc:  # keep the service alive
        _set(platform, status="error", message="任务异常: %s" % exc)
        publish("error", {"platform": platform, **state(platform)})
    finally:
        # Preserve the worker's real outcome (completed / needs_login / blocked
        # / error); only fall back to "stopped" for user-initiated stops.
        with _lock:
            outcome = _state[platform]["status"]
        if outcome in ("completed", "needs_login", "blocked", "error", "waiting_browser"):
            _set(platform, running=False)
        else:
            _set(platform, running=False, status="stopped", message="任务已停止")
        publish("status", {"platform": platform, **state(platform)})


def start(platform: str):
    with _lock:
        if _state[platform]["running"]:
            return {"success": False, "message": "任务已在运行", **state(platform)}
        _state[platform].update(running=True, status="starting", message="启动中",
                                started_at=datetime.now().isoformat(timespec="seconds"),
                                scanned=0, delivered=0)
    flag = threading.Event()
    _stop_flags[platform] = flag
    t = threading.Thread(target=_worker, args=(platform, flag), daemon=True,
                          name="getjobs-%s" % platform)
    _threads[platform] = t
    t.start()
    publish("status", {"platform": platform, **state(platform)})
    return {"success": True, "message": "任务已启动", **state(platform)}


def stop(platform: str):
    flag = _stop_flags.get(platform)
    if flag:
        flag.set()
    with _lock:
        _state[platform]["running"] = False
    _set(platform, status="stopping", message="正在停止")
    publish("status", {"platform": platform, **state(platform)})
    return {"success": True, "message": "停止信号已发送", **state(platform)}


# ------------------------------------------------------------------ login sessions
_login_state = {p: {"state": "idle", "message": ""} for p in PLATFORMS}
_login_stop: dict[str, threading.Event] = {}


def login_status(platform: str | None = None):
    with _lock:
        if platform:
            return dict(_login_state[platform])
        return {p: dict(v) for p, v in _login_state.items()}


def _set_login(platform: str, state_: str, message: str):
    with _lock:
        _login_state[platform] = {"state": state_, "message": message}
    publish("login", {"platform": platform, **login_status(platform)})


def start_login(platform: str):
    with _lock:
        if _login_state[platform]["state"] == "waiting_user":
            return {"success": False, "message": "登录窗口已打开", **login_status(platform)}
    flag = threading.Event()
    _login_stop[platform] = flag

    def task():
        try:
            from .worker import run_login
            run_login(platform, lambda s, m: _set_login(platform, s, m))
        except Exception as exc:
            _set_login(platform, "error", str(exc)[:200])

    threading.Thread(target=task, daemon=True,
                     name="getjobs-login-%s" % platform).start()
    return {"success": True, "message": "正在打开登录窗口", **login_status(platform)}


def finish_login(platform: str):
    flag = _login_stop.get(platform)
    if flag:
        flag.set()
    return {"success": True, "message": "正在保存 Cookie 并关闭窗口",
            **login_status(platform)}


def login_stop_requested(platform: str):
    flag = _login_stop.get(platform)
    return bool(flag and flag.is_set())


def fingerprint():
    return {
        "engine": "python-playwright-chromium",
        "platforms": list(PLATFORMS),
        "search_urls": SEARCH_URLS,
        "job_selectors": JOB_SELECTORS,
        "browser": browser_status(),
    }
