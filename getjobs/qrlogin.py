"""In-page QR-code login for BOSS and Zhilian.

The platform page asks this module for a login QR code; a daemon thread keeps a
real browser session alive, fetches the platform's own QR-code API (no third
party imitation), polls the real login-status endpoint, and on success exports
the resulting cookies to the database so the collection workers can reuse them.

Flows (reverse-engineered from each site's own login bundle):
  BOSS    POST /wapi/zppassport/captcha/randkey  -> shortRandKey
          GET  /wapi/zppassport/qrcode/getMpCode -> zpData.mpCodeUrl (mini-program code)
          GET  /wapi/zppassport/qrcode/scanByMp -> {"scaned": bool}
          GET  /wapi/zppassport/qrcode/loginConfirm -> final login
  Zhilian GET  /napi/wechat-qrcode        -> data.path (WeChat QR), validateId
          GET  /napi/wechat-qrcode-login -> data.code == 102004 means "not verified"

Nothing here bypasses a login wall: the QR code and the confirmation both come
from the platform itself, and a real person must scan with their phone.
"""
from __future__ import annotations

import base64
import json
import threading
import time
from datetime import datetime

from . import db, runtime, worker

SUPPORTED = ("boss", "zhilian")

ENTRY = {
    "boss": "https://www.zhipin.com/",
    "zhilian": "https://passport.zhaopin.com/login",
}

ZHILIAN_APP_ID = "9f69dd17cf834693b04e06dd5e9b5728"
ZHILIAN_REDIRECT = "https%3A%2F%2Fi.zhaopin.com%2Fblank"
ZHILIAN_REFER = "121126445"


def _blank():
    return {
        "state": "idle", "message": "未启动", "qr_base64": "", "qr_url": "",
        "expires_at": None, "started_at": None, "platform": None,
    }


_sessions = {p: _blank() for p in SUPPORTED}
_lock = threading.Lock()
_stops: dict[str, threading.Event] = {}
_threads: dict[str, threading.Thread] = {}


def state(platform: str | None = None):
    with _lock:
        if platform:
            return dict(_sessions.get(platform, _blank()))
        return {p: dict(v) for p, v in _sessions.items()}


def _set(platform: str, **kw):
    with _lock:
        _sessions[platform].update(kw)
        cur = dict(_sessions[platform])
    runtime.publish("qrlogin", {"platform": platform, **cur})
    return cur


def _alive(platform: str):
    t = _threads.get(platform)
    return bool(t and t.is_alive())


def start(platform: str):
    if platform not in SUPPORTED:
        out = {"success": False, "message": "该平台暂不支持页面内扫码登录"}
        if platform in _sessions:
            out.update(state(platform))
        return out
    if _alive(platform) and _sessions[platform]["state"] in ("ready", "scanned", "starting"):
        return {"success": True, "message": "扫码会话已在进行中", **state(platform)}
    ready, _exe, reason = worker.browser_ready()
    if not ready:
        _set(platform, state="error", message="浏览器未就绪：%s" % reason)
        return {"success": False, "message": reason, **state(platform)}

    flag = threading.Event()
    _stops[platform] = flag
    with _lock:
        _sessions[platform] = {**_blank(), "platform": platform,
                              "state": "starting", "message": "正在向平台请求登录二维码…",
                              "started_at": datetime.now().isoformat(timespec="seconds")}

    def task():
        try:
            _run(platform, flag)
        except Exception as exc:
            _set(platform, state="error", message="扫码会话异常: %s" % str(exc)[:200])

    t = threading.Thread(target=task, daemon=True, name="getjobs-qrlogin-%s" % platform)
    _threads[platform] = t
    t.start()
    return {"success": True, "message": "正在获取登录二维码", **state(platform)}


def cancel(platform: str):
    flag = _stops.get(platform)
    if flag:
        flag.set()
    return _set(platform, state="cancelled", message="扫码会话已取消", qr_base64="")


def _download_base64(context, url: str):
    """Fetch the real QR image through the browser context, return a data URI."""
    resp = context.request.get(url, timeout=30000)
    body = resp.body()
    if not body:
        return ""
    ct = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
    # Some CDNs mislabel JPEG as PNG; trust the magic bytes so the data URI renders.
    if body.startswith(b"\xff\xd8\xff"):
        ct = "image/jpeg"
    elif body.startswith(b"\x89PNG"):
        ct = "image/png"
    elif body.startswith(b"GIF8"):
        ct = "image/gif"
    elif not ct.startswith("image/"):
        ct = "image/png"
    return "data:%s;base64,%s" % (ct, base64.b64encode(body).decode("ascii"))


def _boss_qr(page):
    return page.evaluate("""async () => {
        const r = await fetch("/wapi/zppassport/captcha/randkey", {
            method: "POST", credentials: "include",
            headers: {"Content-Type": "application/x-www-form-urlencoded"},
            body: "pk=header-login"});
        const d = await r.json();
        const key = (d.zpData || {}).shortRandKey;
        if (!key) return {error: "randkey failed: " + JSON.stringify(d).slice(0,200)};
        const q = await fetch("/wapi/zppassport/qrcode/getMpCode?uuid=" + key + "&width=200",
                              {credentials: "include"});
        const m = await q.json();
        const url = (m.zpData || {}).mpCodeUrl;
        if (!url) return {error: "getMpCode failed: " + JSON.stringify(m).slice(0,200)};
        return {key: key, url: url, expire: 180};
    }""")


def _zhilian_qr(page):
    return page.evaluate("""async (args) => {
        const t = Date.now();
        const u = "/napi/wechat-qrcode?appID=" + args.appId +
                  "&sessionId=&thirdVerifyId=&verifyType=1&time=" + t +
                  "&refer=" + args.refer + "&redirectURL=" + args.redirect;
        const q = await fetch(u, {credentials: "include"});
        const d = await q.json();
        const data = d.data || {};
        if (!data.path) return {error: "wechat-qrcode failed: " + JSON.stringify(d).slice(0,200)};
        return {validateId: data.validateId, url: data.path,
                expire: data.expireSeconds || 600, time: t,
                appId: args.appId, refer: args.refer, redirect: args.redirect};
    }""", {"appId": ZHILIAN_APP_ID, "refer": ZHILIAN_REFER, "redirect": ZHILIAN_REDIRECT})


def _boss_poll(page, key):
    return page.evaluate("""async (key) => {
        const r = await fetch("/wapi/zppassport/qrcode/scanByMp?uuid=" + key,
                              {credentials: "include"});
        const t = await r.text();
        let d = {}; try { d = JSON.parse(t); } catch (e) { d = {raw: t.slice(0,200)}; }
        return {scanned: !!d.scaned, raw: d};
    }""", key)


def _zhilian_poll(page, info):
    return page.evaluate("""async (a) => {
        const u = "/napi/wechat-qrcode-login?appID=" + a.appId +
                  "&rememberMe=true&validateId=" + a.validateId + "&_=" + Date.now() +
                  "&sessionId=&thirdVerifyId=&verifyType=1&time=" + a.time +
                  "&refer=" + a.refer + "&redirectURL=" + a.redirect;
        const r = await fetch(u, {credentials: "include"});
        const t = await r.text();
        let d = {}; try { d = JSON.parse(t); } catch (e) { d = {raw: t.slice(0,200)}; }
        const data = d.data || {};
        // 102004 = QR not yet verified; anything else with tokens/userInfo = logged in
        const loggedIn = d.code === 200 && data.code !== 102004 &&
                          (!!data.at || !!data.rt || !!data.userInfo || !!data.mobile);
        const scanned = d.code === 200 && data.code !== 102004;
        return {scanned: scanned, loggedIn: loggedIn, raw: {code: d.code, sub: data.code, message: data.message}};
    }""", info)


def _run(platform: str, flag: threading.Event):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = worker.launch_browser(pw)
        context = browser.new_context(
            viewport={"width": 1440, "height": 900},
            locale="zh-CN", timezone_id="Asia/Shanghai")
        page = context.new_page()
        try:
            page.goto(ENTRY[platform], wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(3000)
        except Exception as exc:
            _set(platform, state="error", message="打开登录域失败: %s" % str(exc)[:160])
            browser.close()
            return

        info = _boss_qr(page) if platform == "boss" else _zhilian_qr(page)
        if info.get("error"):
            _set(platform, state="error", message=info["error"])
            browser.close()
            return
        try:
            data_uri = _download_base64(context, info["url"])
        except Exception as exc:
            data_uri = ""
            _set(platform, state="ready", qr_url=info["url"], qr_base64="",
                 message="二维码已获取，但图片下载失败（可直接打开图片链接）：%s" % str(exc)[:100])
        if data_uri:
            expires = datetime.fromtimestamp(time.time() + info.get("expire", 300)).isoformat(timespec="seconds")
            _set(platform, state="ready", qr_base64=data_uri, qr_url=info["url"],
                 expires_at=expires,
                 message=("请用微信【扫一扫】小程序码并确认登录" if platform == "boss"
                          else "请用微信【扫一扫】关注「智联招聘APP」公众号完成登录"))

        deadline = time.time() + info.get("expire", 300)
        was_scanned = False
        while time.time() < deadline and not flag.is_set():
            try:
                if platform == "boss":
                    res = _boss_poll(page, info["key"])
                    if res.get("scanned"):
                        if not was_scanned:
                            was_scanned = True
                            _set(platform, state="scanned", message="已扫码，正在等待平台确认登录…")
                        # The site's own bundle calls loginConfirm after scanByMp reports a scan.
                        try:
                            page.evaluate("""async (key) => {
                                await fetch("/wapi/zppassport/qrcode/scan?uuid=" + key,
                                           {credentials:"include"});
                                await fetch("/wapi/zppassport/qrcode/loginConfirm?uuid=" + key,
                                            {credentials:"include"});
                            }""", info["key"])
                        except Exception:
                            pass
                        cookies = context.cookies()
                        logged = any(c["name"] in ("__zp_stoken__", "bstoken_v2", "geek_zp_token", "zp_token")
                                    for c in cookies)
                        if logged:
                            _finish(platform, context, "BOSS直聘扫码登录成功")
                            break
                else:
                    res = _zhilian_poll(page, info)
                    if res.get("loggedIn"):
                        _finish(platform, context, "智联招聘扫码登录成功")
                        break
                    if res.get("scanned") and not was_scanned:
                        was_scanned = True
                        _set(platform, state="scanned", message="已扫码，请在手机上确认登录…")
            except Exception:
                pass
            time.sleep(2)

        if not flag.is_set() and _sessions[platform]["state"] in ("ready", "scanned", "starting"):
            _set(platform, state="expired", message="二维码已过期，请重新获取", qr_base64="")
        try:
            browser.close()
        except Exception:
            pass


def _finish(platform: str, context, message: str):
    try:
        cookies = context.cookies()
        db.save_cookie(platform, json.dumps(cookies, ensure_ascii=False))
        _set(platform, state="logged_in", qr_base64="",
             message="%s，已保存 %s 个 Cookie（采集任务会自动复用）" % (message, len(cookies)))
        runtime.publish("status", {"platform": platform, **runtime.state(platform)})
    except Exception as exc:
        _set(platform, state="error", message="保存登录态失败: %s" % str(exc)[:150])
