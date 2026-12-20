"""REST API - Python replacement for the 60+ Spring Boot endpoints."""
from __future__ import annotations

import json
import os
import time
import urllib.request
from typing import Any

from fastapi import APIRouter, File, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse

from . import db, runtime

router = APIRouter(prefix="/api")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from .storage import paths

RESUME_PATH = paths.resume_path()


def ok(data: Any = None, message: str = "ok"):
    return {"success": True, "data": data, "message": message}


def fail(message: str, code: int = 400):
    return JSONResponse({"success": False, "data": None, "message": message}, status_code=code)


async def body(request: Request) -> dict:
    try:
        v = await request.json()
        return v if isinstance(v, dict) else {"value": v}
    except Exception:
        try:
            return dict(await request.form())
        except Exception:
            return {}


# ---------------------------------------------------------------- health
@router.get("/health")
def health():
    return {"service": "GetJobs", "status": "UP", "timestamp": int(time.time() * 1000)}


# ---------------------------------------------------------------- config kv
@router.get("/config/health")
def config_health():
    return ok({"database": os.path.exists(db.DB_PATH), "keys": len(db.all_kv())})


@router.get("/config")
def config_all():
    return ok(db.all_kv())


@router.get("/config/{key}")
def config_get(key: str):
    r = db.get_kv(key)
    return ok(r) if r else fail("配置项不存在: %s" % key, 404)


@router.put("/config/{key}")
async def config_put(key: str, request: Request):
    data = await body(request)
    value = data.get("value", data.get("config_value", ""))
    return ok(db.set_kv(key, str(value)), "已保存")


@router.post("/cookie/save")
async def cookie_save(request: Request):
    data = await body(request)
    platform = data.get("platform", "boss")
    if platform not in db.PLATFORMS:
        return fail("未知平台")
    return ok(db.save_cookie(platform, str(data.get("cookie", data.get("cookie_value", "")))), "Cookie 已保存")


# ---------------------------------------------------------------- AI
@router.get("/ai/config")
def ai_config_get():
    return ok(db.ai_config())


@router.post("/ai/config")
async def ai_config_post(request: Request):
    data = await body(request)
    return ok(db.save_ai_config(data.get("introduce"), data.get("prompt")), "AI 配置已保存")


@router.get("/ai/health")
def ai_health():
    kv = db.all_kv()
    base = kv.get("BASE_URL", {}).get("config_value", "")
    return ok({"configured": bool(base), "base_url": base,
                "model": kv.get("MODEL", {}).get("config_value", "")})


@router.get("/ai/chat")
def ai_chat(q: str = ""):
    kv = db.all_kv()
    base = kv.get("BASE_URL", {}).get("config_value", "").rstrip("/")
    key = kv.get("API_KEY", {}).get("config_value", "")
    model = kv.get("MODEL", {}).get("config_value", "")
    if not base or not key:
        return fail("未配置 BASE_URL / API_KEY")
    payload = json.dumps({"model": model, "messages": [{"role": "user", "content": q}]}).encode()
    req = urllib.request.Request(base + "/chat/completions", data=payload,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            result = json.loads(resp.read().decode())
        return ok(result["choices"][0]["message"]["content"])
    except Exception as exc:
        return fail("AI 调用失败: %s" % exc, 502)


# ---------------------------------------------------------------- boss config extras
@router.get("/boss/config")
def boss_config_get():
    return ok(db.config_row("boss_config"))


@router.put("/boss/config")
async def boss_config_put(request: Request):
    return ok(db.update_config_row("boss_config", await body(request)), "Boss 配置已保存")


@router.get("/boss/config/options/{type}")
def boss_options(type: str):
    return ok(db.options("boss", type))


@router.get("/boss/config/blacklist")
def blacklist_get():
    return ok(db.blacklist())


@router.post("/boss/config/blacklist")
async def blacklist_add(request: Request):
    data = await body(request)
    value = data.get("value", "")
    type_ = data.get("type", "company")
    if not value:
        return fail("value 不能为空")
    return ok({"id": db.add_blacklist(type_, str(value))}, "已加入黑名单")


@router.delete("/boss/config/blacklist/{id}")
def blacklist_del(id: int):
    return ok({"deleted": db.del_blacklist(id)})


@router.post("/boss/config/resume-image")
async def resume_upload(file: UploadFile = File(...)):
    os.makedirs(os.path.dirname(RESUME_PATH), exist_ok=True)
    content = await file.read()
    with open(RESUME_PATH, "wb") as fh:
        fh.write(content)
    return ok({"size": len(content), "path": RESUME_PATH}, "简历图片已上传")


@router.get("/boss/config/resume-image/content")
def resume_content():
    from fastapi.responses import FileResponse
    if not os.path.exists(RESUME_PATH):
        return fail("尚未上传简历图片", 404)
    return FileResponse(RESUME_PATH)


# ---------------------------------------------------------------- platform routers
def _login_status(platform: str):
    c = db.cookie(platform) or {}
    return {"platform": platform, "logged_in": bool(c.get("cookie_value")),
            "updated_at": c.get("updated_at")}


def make_platform_router(platform: str) -> APIRouter:
    r = APIRouter(prefix="/api/" + platform)

    @r.get("/health")
    def p_health():
        return ok({"platform": platform, "status": "UP", **runtime.state(platform)})

    @r.get("/config")
    def p_config():
        return ok(db.config_row(db.CONFIG_TABLES[platform]))

    @r.put("/config")
    async def p_config_put(request: Request):
        return ok(db.update_config_row(db.CONFIG_TABLES[platform], await body(request)), "配置已保存")

    @r.get("/config/options/{type}")
    def p_options(type: str):
        return ok(db.options(platform, type))

    @r.get("/login-status")
    def p_login_status():
        return ok({**_login_status(platform), "session": runtime.login_status(platform)})

    @r.post("/login")
    def p_login():
        return ok(runtime.start_login(platform),
                  "已在 WSLg 桌面打开验证窗口，人工完成一次人机验证后会自动采集并持久化会话")

    @r.post("/login-finish")
    def p_login_finish():
        return ok(runtime.finish_login(platform), "正在保存 Cookie 并关闭登录窗口")

    @r.get("/qr-login")
    def p_qr_get():
        from . import qrlogin
        return ok(qrlogin.state(platform), "扫码登录状态")

    @r.post("/qr-login")
    def p_qr_start():
        from . import qrlogin
        return ok(qrlogin.start(platform), "已请求登录二维码")

    @r.post("/qr-login/cancel")
    def p_qr_cancel():
        from . import qrlogin
        return ok(qrlogin.cancel(platform), "扫码会话已取消")

    @r.post("/logout")
    def p_logout():
        return ok(db.clear_cookie(platform), "已退出登录")

    @r.get("/cookie")
    def p_cookie():
        return ok(db.cookie(platform))

    @r.post("/save-cookie")
    async def p_save_cookie(request: Request):
        data = await body(request)
        return ok(db.save_cookie(platform, str(data.get("cookie", data.get("cookie_value", "")))),
                 "Cookie 已保存")

    @r.post("/start")
    def p_start():
        return ok(runtime.start(platform))

    @r.post("/stop")
    def p_stop():
        return ok(runtime.stop(platform))

    @r.get("/status")
    def p_status():
        return ok({"platform": platform, **runtime.state(platform)})

    @r.get("/stats")
    def p_stats():
        return ok(db.stats(platform))

    @r.get("/list")
    def p_list(limit: int = 50, offset: int = 0):
        return ok(db.list_data(platform, limit, offset))

    @r.get("/reload")
    def p_reload():
        return ok({"platform": platform, **db.stats(platform)}, "已重新载入")

    @r.get("/stream")
    def p_stream():
        return StreamingResponse(runtime.event_stream(platform),
                                 media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache"})

    if platform == "51job":
        @r.get("/config/options/jobArea")
        def p_job_area():
            return ok(db.options("51job", "jobArea"))

        @r.get("/config/options/salary")
        def p_salary_area():
            return ok(db.options("51job", "salary"))

    if platform == "zhilian":
        @r.get("/config/options/city")
        def p_city():
            return ok(db.options("zhilian", "city"))

    if platform == "boss":
        @r.post("/execute")
        async def p_execute(request: Request):
            data = await body(request)
            return ok(runtime.start("boss"), "已触发执行: %s" % data.get("action", "deliver"))

        @r.get("/chat")
        def p_chat():
            return ok({"platform": "boss", "messages": []})

    return r


@router.get("/jobs/login-status/stream")
def login_status_stream():
    return StreamingResponse(runtime.event_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------- playwright
pw = APIRouter(prefix="/api/playwright")


@pw.get("/status")
def pw_status():
    return ok({"browser": runtime.browser_status(), "tasks": runtime.state(),
               "login_sessions": runtime.login_status()})


@pw.get("/fingerprint")
def pw_fingerprint():
    return ok(runtime.fingerprint())


@pw.get("/diagnose")
def pw_diagnose():
    return ok({"database": os.path.exists(db.DB_PATH),
               "tables": len(db.rows("select name from sqlite_master where type='table'")),
               "browser": runtime.browser_status(),
               "tasks": runtime.state()})


@pw.get("/test-navigate")
def pw_test_navigate(url: str = "https://www.zhipin.com"):
    from .worker import browser_ready, launch_browser
    ready, exe, reason = browser_ready()
    if not ready:
        return ok({"url": url, "available": False, "message": reason})
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = launch_browser(p)
            page = browser.new_page()
            resp = page.goto(url, wait_until="domcontentloaded", timeout=30000)
            result = {"url": url, "available": True,
                      "http_status": resp.status if resp else None,
                      "final_url": page.url, "title": page.title(),
                      "executable": exe}
            browser.close()
        return ok(result, "导航测试完成")
    except Exception as exc:
        return ok({"url": url, "available": False, "message": str(exc)[:300]},
                  "导航测试失败")


@pw.get("/probe")
def pw_probe(platform: str = "", persistent: bool = False):
    """Open all four search pages (or one) and report real outcomes.

    With persistent=true, platforms that have a saved verification profile are
    opened in that exact browser session (same UA/IP/fingerprint).
    """
    from . import worker
    targets = [platform] if platform and platform in db.PLATFORMS else list(db.PLATFORMS)
    result = worker.probe(targets, persistent=persistent)
    return ok(result, "四平台连通性自检完成（persistent=%s）" % persistent)


def all_routers():
    return [router] + [make_platform_router(p) for p in db.PLATFORMS] + [pw]
