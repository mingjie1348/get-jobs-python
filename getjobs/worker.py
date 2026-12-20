"""Platform workers: real browser automation via playwright-python.

A bundled Chromium (installed with ``python -m playwright install chromium``)
is used, so no system Chrome / sudo is required. Saved cookies are injected so
platforms with a login wall can still be reached.

Two of the four platforms (BOSS, Zhilian) gate search results behind a real
human-verification challenge (geetest image picking / Tencent EdgeOne
checkbox). Automation must not solve those challenges: instead ``run_login``
opens a headed WSLg window on the real verification page, waits for a human to
pass it once, then continues collecting **in the same browser session** and
persists that session (``.pw-profile/<platform>``) for later workers.

The worker never fabricates deliveries: it reports ``running`` -> ``completed``
/ ``needs_login`` / ``blocked`` with the real page outcome.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from urllib.parse import quote

from . import db, runtime

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BROWSERS_PATH = os.environ.get(
    "PLAYWRIGHT_BROWSERS_PATH", os.path.join(_ROOT, ".pw-browsers"))
# Persistent browser profiles keep human-verification state (cookies,
# localStorage, device fingerprint) across restarts.
PROFILE_ROOT = os.path.join(_ROOT, ".pw-profile")

COOKIE_DOMAIN = {
    "boss": ".zhipin.com",
    "liepin": ".liepin.com",
    "51job": ".51job.com",
    "zhilian": ".zhaopin.com",
}

LOGIN_URL_HINTS = ("login", "passport", "captcha", "verify", "security-check")
LOGIN_TEXT_HINTS = ("扫码登录", "请先登录", "登录后查看", "账号密码登录",
                    "验证码登录", "安全验证", "请登录",
                    "Security Verification", "Verifying the safety",
                    "Please check the box", "Protected by Tencent Cloud EdgeOne",
                    "正在验证连接安全性")

# Liepin blanks the tab when a custom user-agent is injected, so the browser's
# own UA is kept. Only locale / timezone / viewport are overridden.
UA = None


# ------------------------------------------------------------------ browser env
def chromium_executable():
    """Return the first usable browser binary, or None."""
    for p in ("/opt/google/chrome/chrome", "/usr/bin/google-chrome",
              "/usr/bin/chromium", "/usr/bin/chromium-browser"):
        if os.path.isfile(p) and os.access(p, os.X_OK):
            return p
    layouts = ("chrome-linux64/chrome", "chrome-linux/chrome",
               "chrome-linux64/headless_shell", "chrome-linux/headless_shell",
               "chrome-headless-shell-linux64/chrome-headless-shell")
    for root in (BROWSERS_PATH, os.path.expanduser("~/.cache/ms-playwright")):
        if not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root), reverse=True):
            for rel in layouts:
                path = os.path.join(root, name, rel)
                if os.path.isfile(path):
                    if not os.access(path, os.X_OK):
                        try:
                            os.chmod(path, 0o755)
                        except OSError:
                            continue
                    return path
    return None


def full_chrome_executable():
    """Complete Chrome (needed for headed WSLg windows / persistent profiles)."""
    for root in (BROWSERS_PATH, os.path.expanduser("~/.cache/ms-playwright")):
        if not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root), reverse=True):
            if not name.startswith("chromium-"):
                continue
            for rel in ("chrome-linux64/chrome", "chrome-linux/chrome"):
                path = os.path.join(root, name, rel)
                if os.path.isfile(path):
                    return path
    return None


def browser_ready():
    """(ready, executable_path, reason)."""
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError:
        return False, None, "playwright-python 未安装"
    exe = chromium_executable()
    if not exe:
        return False, None, "未找到 Chromium（请执行 python -m playwright install chromium）"
    return True, exe, ""


def launch_browser(p, headless: bool = True):
    exe, args = chromium_executable(), [
        "--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu",
        "--disable-blink-features=AutomationControlled",
        "--window-size=1440,900",
    ]
    kwargs = {"headless": headless, "args": args}
    if exe:
        kwargs["executable_path"] = exe
    return p.chromium.launch(**kwargs)


def profile_dir(platform: str):
    return os.path.join(PROFILE_ROOT, platform)


def has_profile(platform: str):
    d = profile_dir(platform)
    return os.path.isdir(d) and bool(os.listdir(d))


def launch_persistent(p, platform: str, headless: bool = True):
    """Launch a persistent browser context backed by a per-platform profile.

    ``launch_persistent_context`` returns a BrowserContext (not a Browser), but
    it exposes the same ``new_page`` / ``cookies`` / ``close`` surface used here.
    """
    exe = full_chrome_executable() or chromium_executable()
    os.makedirs(profile_dir(platform), exist_ok=True)
    kwargs = {
        "headless": headless,
        "viewport": {"width": 1440, "height": 900},
        "locale": "zh-CN",
        "timezone_id": "Asia/Shanghai",
        "args": ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu",
                 "--disable-blink-features=AutomationControlled",
                 "--window-size=1440,900"],
    }
    if exe:
        kwargs["executable_path"] = exe
    return p.chromium.launch_persistent_context(profile_dir(platform), **kwargs)


# ------------------------------------------------------------------ config -> url
def _keywords(cfg: dict):
    raw = cfg.get("keywords") or "[]"
    try:
        arr = json.loads(raw) if isinstance(raw, str) else raw
        if isinstance(arr, list) and arr:
            return [str(x) for x in arr]
    except (ValueError, TypeError):
        pass
    return [str(raw)] if raw else [""]


def _city_code(platform: str, cfg: dict):
    """Resolve a city name in config to the platform's numeric/dqs code."""
    raw = ""
    for key in ("city_code", "city", "job_area"):
        if cfg.get(key):
            raw = str(cfg[key])
            break
    if not raw:
        return ""
    if raw.startswith("["):
        try:
            arr = json.loads(raw)
            raw = str(arr[0]) if arr else ""
        except ValueError:
            raw = ""
    if not raw:
        return ""
    if raw.isdigit():
        return raw
    table = db.OPTION_TABLES[platform]
    hit = db.row("select code from %s where name = ? or code = ? limit 1" % table,
                 (raw, raw))
    return str(hit["code"]) if hit else raw


def search_url(platform: str, cfg: dict, keyword_index: int = 0):
    kws = _keywords(cfg)
    kw = quote(kws[keyword_index % len(kws)])
    city = quote(_city_code(platform, cfg))
    return runtime.SEARCH_URLS[platform].format(keyword=kw, city=city)


def _cookies(platform: str):
    """Accept either a playwright JSON cookie array or a 'k=v; k=v' string."""
    c = db.cookie(platform) or {}
    raw = (c.get("cookie_value") or "").strip()
    if not raw:
        return []
    domain = COOKIE_DOMAIN[platform]
    if raw.lstrip().startswith("["):
        try:
            arr = json.loads(raw)
            out = []
            for x in arr:
                if isinstance(x, dict) and x.get("name"):
                    out.append({"name": str(x["name"]),
                                "value": str(x.get("value", "")),
                                "domain": x.get("domain") or domain,
                                "path": x.get("path") or "/"})
            return out
        except ValueError:
            return []
    out = []
    for part in raw.split(";"):
        if "=" in part:
            name, value = part.strip().split("=", 1)
            if name:
                out.append({"name": name.strip(), "value": value.strip(),
                            "domain": domain, "path": "/"})
    return out


def inject_saved_cookies(context, platform: str):
    """Best-effort injection of manually saved cookies into a fresh profile."""
    cookies = _cookies(platform)
    if cookies:
        try:
            context.add_cookies(cookies)
        except Exception:
            pass
    return len(cookies)


# ------------------------------------------------------------------ persistence
def _insert_job(platform: str, job: dict):
    table = db.DATA_TABLES[platform]
    cols = [c for c in db.columns(table) if c in job and job[c] is not None]
    if not cols:
        return False
    placeholders = ", ".join("?" for _ in cols)
    try:
        db.execute("insert or ignore into %s (%s) values (%s)" %
                   (table, ", ".join(cols), placeholders), [job[c] for c in cols])
        return True
    except Exception:
        return False


COMPANY_RE = __import__("re").compile(
    r"(公司|实验室|研究院|集团|中心|科技|有限|股份|银行|事务所|大学|医院)")


def _parse_card(text: str):
    """Extract (title, salary, company) from real card text.

    Card layouts differ per platform (Liepin inserts 【 city 】 markers, 51job
    puts salary/company on lines 2/3), so use field heuristics instead of fixed
    line positions.
    """
    import re
    lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
    title = lines[0] if lines else "未知岗位"
    salary, company = "", ""
    for ln in lines[1:]:
        if len(ln) > 60:
            continue
        if (not salary and re.search(r"\d|面议", ln)
                and re.search(r"[kK万薪元]|/|·", ln)):
            salary = ln
            continue
        if (not company and COMPANY_RE.search(ln)
                and not re.search(r"\d+[-~]\d+", ln)):
            company = ln
    if not company:
        # Fallback: first line after the title that reads like an employer
        # (not salary, not a bare location / experience / degree token).
        for ln in lines[1:]:
            if not (4 <= len(ln) <= 60):
                continue
            if re.search(r"[kK万薪元]|/|·|区$|年以上|应届|经验|学历|本科|大专|硕士|博士|人$", ln):
                continue
            company = ln
            break
    return title, salary, company


def _card_to_job(platform: str, text: str, index: int):
    title, salary, company = _parse_card(text)
    digest = hashlib.md5((platform + "|" + (text or "")[:400]).encode(
        "utf-8", "replace")).hexdigest()[:12]
    stamp = db.now()
    return {
        "job_id": "%s-%s" % (platform, digest),
        "encrypt_id": "%s-%s" % (platform, digest),
        "job_title": title,
        "job_name": title,
        "job_link": "",
        "job_url": "",
        "job_salary_text": salary,
        "salary": salary,
        "job_area": "",
        "location": "",
        "company_name": company,
        "comp_name": company,
        "hr_name": "",
        "delivered": 0,
        "delivery_status": "未投递",
        "create_time": stamp,
        "created_at": stamp,
        "update_time": stamp,
        "updated_at": stamp,
    }


# ------------------------------------------------------------------ page checks
DISCOVER_JS = r"""() => {
    const stats = {};
    document.querySelectorAll("div,li,section,article").forEach(e => {
        const c = (typeof e.className === "string") ? e.className.trim() : "";
        if (!c) return;
        const txt = (e.innerText || "").trim();
        const lines = txt.split("\n").map(x => x.trim()).filter(Boolean);
        if (lines.length < 3 || txt.length > 800) return;
        const salaryish = lines.slice(1, 5).some(x => /(\d|万|K|k|元|薪|面议|·)/.test(x));
        if (!salaryish) return;
        const keys = c.split(/\s+/).filter(x => /job|card|position|item/i.test(x));
        for (const k of keys) stats[k] = (stats[k] || 0) + 1;
    });
    return Object.entries(stats).sort((a,b) => b[1]-a[1]).slice(0,10);
}"""


def _discover_selector(page, fallback: str):
    """Find a plausible job-card selector when the configured one misses.

    Only inspects real DOM text; never invents job data.
    """
    try:
        pairs = page.evaluate(DISCOVER_JS)
    except Exception:
        return fallback, 0
    for key, _hits in pairs:
        key = str(key).replace("'", "").replace('"', "")
        if not key:
            continue
        sel = '[class~="%s"]' % key
        try:
            cnt = page.locator(sel).count()
            if cnt < 3:
                continue
            sample = page.locator(sel).nth(0).inner_text(timeout=3000)
            if len([x for x in (sample or "").splitlines() if x.strip()]) < 3:
                continue
        except Exception:
            continue
        return sel, cnt
    return fallback, 0


def _is_login_wall(url: str, title: str, text: str):
    u = (url or "").lower()
    if any(k in u for k in LOGIN_URL_HINTS):
        return True
    head = ((title or "") + " " + (text or "")[:400])
    return any(k in head for k in LOGIN_TEXT_HINTS)


def _inspect(platform: str, page, info: dict):
    """Fill in page outcome fields after navigation (shared by both openers)."""
    info["final_url"] = page.url
    try:
        info["title"] = page.title()
    except Exception:
        info["title"] = ""
    try:
        info["text_head"] = page.locator("body").inner_text(timeout=5000)[:600]
    except Exception:
        info["text_head"] = ""
    info["login_wall"] = _is_login_wall(info["final_url"], info["title"], info["text_head"])
    configured = runtime.JOB_SELECTORS[platform]
    info["selector_used"] = configured
    try:
        info["cards"] = page.locator(configured).count()
    except Exception:
        info["cards"] = 0
    if not info["cards"]:
        sel, n = _discover_selector(page, configured)
        info["selector_used"], info["cards"] = sel, n
    info["available"] = True
    return info


def open_search(platform: str, cfg: dict, keyword_index: int = 0):
    """Open the platform search page honestly. Returns (result_dict, browser_ctx).

    Caller must close the returned (p_context, browser, page) tuple.
    """
    from playwright.sync_api import sync_playwright

    url = search_url(platform, cfg, keyword_index)
    pw = sync_playwright().start()
    browser = launch_browser(pw)
    context = browser.new_context(
        viewport={"width": 1440, "height": 900},
        locale="zh-CN", timezone_id="Asia/Shanghai")
    injected = inject_saved_cookies(context, platform)
    page = context.new_page()
    info = {"platform": platform, "url": url, "cookie_injected": bool(injected)}
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
        info["http_status"] = resp.status if resp else None
        page.wait_for_timeout(3000)
        # Liepin occasionally blanks the tab; retry with a fresh page.
        if page.url in ("about:blank", ""):
            for _ in range(2):
                page.wait_for_timeout(1500)
                try:
                    page.close()
                except Exception:
                    pass
                page = context.new_page()
                try:
                    resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
                    page.wait_for_timeout(3500)
                    info["http_status"] = resp.status if resp else None
                except Exception:
                    pass
                if page.url not in ("about:blank", ""):
                    break
    except Exception as exc:
        info.update({"available": False, "error": str(exc)[:200]})
        return info, (pw, browser, page)
    return _inspect(platform, page, info), (pw, browser, page)


def open_search_persistent(platform: str, cfg: dict, keyword_index: int = 0,
                           headless: bool = True):
    """Reopen search using the saved verification profile (same fingerprint)."""
    from playwright.sync_api import sync_playwright

    url = search_url(platform, cfg, keyword_index)
    pw = sync_playwright().start()
    context = launch_persistent(pw, platform, headless=headless)
    page = context.pages[0] if context.pages else context.new_page()
    info = {"platform": platform, "url": url, "persistent": True,
            "cookie_injected": bool(_cookies(platform))}
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
        info["http_status"] = resp.status if resp else None
        page.wait_for_timeout(3500)
    except Exception as exc:
        info.update({"available": False, "error": str(exc)[:200]})
        return info, (pw, context, page)
    return _inspect(platform, page, info), (pw, context, page)


def _close(ctx):
    pw, browser_or_context, page = ctx
    try:
        browser_or_context.close()
    except Exception:
        pass
    try:
        pw.stop()
    except Exception:
        pass


def probe(platforms=None, timeout_per: int = 45, persistent: bool = False):
    """Connectivity self-check for every platform (no data written)."""
    out = {}
    for p in (platforms or db.PLATFORMS):
        if p not in db.PLATFORMS:
            continue
        try:
            cfg = db.config_row(db.CONFIG_TABLES[p]) or {}
            if persistent and has_profile(p):
                info, ctx = open_search_persistent(p, cfg)
            else:
                info, ctx = open_search(p, cfg)
            _close(ctx)
            info.pop("text_head", None)
            info["verification_profile"] = has_profile(p)
            out[p] = info
        except Exception as exc:
            out[p] = {"platform": p, "available": False, "error": str(exc)[:200]}
    return out


# ------------------------------------------------------------------ collection
def collect_page(platform: str, page, report, limit: int = 100):
    """Collect real job cards from an already-open page into SQLite.

    Used both by the normal worker and by the verification window right after a
    human passes the challenge (same browser session => verification still valid).
    Returns (processed, added, selector).
    """
    configured = runtime.JOB_SELECTORS[platform]
    try:
        n = page.locator(configured).count()
    except Exception:
        n = 0
    selector = configured
    if not n:
        selector, n = _discover_selector(page, configured)
    count = min(n, limit)
    if count == 0:
        return 0, 0, selector
    cards = page.locator(selector)
    added = processed = 0
    for i in range(count):
        try:
            text = cards.nth(i).inner_text(timeout=5000)
        except Exception:
            continue
        # Only real job cards have multiple fields (title / salary / company).
        lines = [x.strip() for x in (text or "").splitlines() if x.strip()]
        if len(lines) < 3:
            continue
        processed += 1
        if _insert_job(platform, _card_to_job(platform, text, i)):
            added += 1
        report(scanned=processed, delivered=added,
                message="已采集 %s/%s，入库 %s" % (processed, count, added))
        time.sleep(0.3)
    return processed, added, selector


# ------------------------------------------------------------------ worker entry
def run_worker(platform: str, flag, report):
    ready, exe, reason = browser_ready()
    if not ready:
        report(status="waiting_browser", message=reason)
        while not flag.wait(1.0):
            pass
        return

    cfg = db.config_row(db.CONFIG_TABLES[platform]) or {}
    url = search_url(platform, cfg)
    report(status="running", message="Chromium 就绪 (%s)，正在打开 %s" %
           (os.path.basename(exe), url))

    info, ctx = open_search(platform, cfg)
    if not info.get("available"):
        _close(ctx)
        report(status="blocked", message="打开搜索页失败：%s" % info.get("error", "未知错误"))
        return

    if info.get("login_wall"):
        _close(ctx)
        # A previously verified persistent session may still be valid: retry in
        # the same fingerprint/UA context before asking for human verification.
        if has_profile(platform):
            report(status="running", message="检测到验证墙，正在复用已保存的验证会话")
            info2, ctx2 = open_search_persistent(platform, cfg)
            if info2.get("available") and not info2.get("login_wall"):
                processed, added, _sel = collect_page(platform, ctx2[2], report)
                _close(ctx2)
                if processed:
                    report(status="completed",
                           message="复用验证会话采集完成：有效卡片 %s 个，入库 %s 条"
                                   % (processed, added))
                    return
            else:
                _close(ctx2)
        report(status="needs_login",
               message="需要人工完成一次人机验证：POST /api/%s/login 打开 WSLg 窗口，"
                       "点一次验证后会自动采集并保存会话" % platform)
        return

    count = min(info.get("cards", 0), 100)
    if count == 0:
        _close(ctx)
        report(status="blocked",
               message="页面已打开（HTTP %s，%s）但未匹配到岗位卡片；可能需要登录或页面结构有变化"
                       % (info.get("http_status"), info.get("title") or info.get("final_url")))
        return

    processed, added, _sel = collect_page(platform, ctx[2], report)
    _close(ctx)
    if processed == 0:
        report(status="blocked", message="匹配到 %s 个卡片但无有效岗位数据" % count)
        return
    report(status="completed",
           message="采集完成：有效卡片 %s 个，入库 %s 条（%s）"
                   % (processed, added, info.get("title") or platform))


# ------------------------------------------------------------------ verify window
LOGIN_PAGES = {
    "boss": "https://www.zhipin.com/web/user/?ka=header-login",
    "liepin": "https://www.liepin.com/",
    "51job": "https://we.51job.com/pc/search",
    "zhilian": "https://sou.zhaopin.com/",
}

CLEAN_TITLE_HINTS = ("登录", "Verification", "安全验证", "正在验证")


def _page_passed_verification(platform: str, page):
    """True when the human has cleared the challenge and job cards are visible."""
    try:
        u, t = page.url, page.title() or ""
    except Exception:
        return False, 0
    clean = not any(k in u.lower() for k in LOGIN_URL_HINTS)
    clean = clean and not any(k in t for k in CLEAN_TITLE_HINTS)
    if not clean:
        return False, 0
    configured = runtime.JOB_SELECTORS[platform]
    try:
        n = page.locator(configured).count()
    except Exception:
        n = 0
    if not n:
        _, n = _discover_selector(page, configured)
    return (n >= 3), n


def run_login(platform: str, on_state, seconds: int = 300):
    """Open a headed WSLg window for a human to pass verification once.

    After the challenge is cleared, collection continues **in the same browser
    session** (verification tokens are bound to IP + UA + fingerprint, so a new
    context would be challenged again). Cookies are exported to the DB and the
    persistent profile is kept for later workers. Never solves a CAPTCHA itself.
    """
    from playwright.sync_api import sync_playwright

    cfg = db.config_row(db.CONFIG_TABLES[platform]) or {}
    url = search_url(platform, cfg)
    if not full_chrome_executable():
        on_state("unavailable", "未找到完整 Chrome（无法打开有头窗口）")
        return
    try:
        with sync_playwright() as p:
            context = launch_persistent(p, platform, headless=False)
            inject_saved_cookies(context, platform)
            page = context.pages[0] if context.pages else context.new_page()
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=60000)
            except Exception:
                pass
            on_state("waiting_user",
                     "已打开验证窗口（%s）：请在 WSLg 桌面完成人机验证，通过后自动采集" % platform)
            deadline = time.time() + seconds
            passed = False
            while time.time() < deadline:
                if runtime.login_stop_requested(platform):
                    break
                passed, _n = _page_passed_verification(platform, page)
                if passed:
                    break
                time.sleep(2)
            try:
                cookies = context.cookies()
                db.save_cookie(platform, json.dumps(cookies, ensure_ascii=False))
            except Exception as exc:
                on_state("error", "保存 Cookie 失败: %s" % str(exc)[:150])
                cookies = []
            if passed:
                on_state("verified", "验证通过，正在同一会话自动采集岗位…")

                def rep(**kw):
                    runtime._set(platform, **kw)
                    runtime.publish("progress", {"platform": platform, **runtime.state(platform)})

                processed, added, _sel = collect_page(platform, page, rep)
                runtime._set(platform, running=False, status="completed",
                            message="人工验证后自动采集完成：有效卡片 %s 个，入库 %s 条"
                                    % (processed, added))
                runtime.publish("status", {"platform": platform, **runtime.state(platform)})
                on_state("completed",
                         "验证通过并采集完成：有效卡片 %s 个，入库 %s 条（会话已持久化）"
                         % (processed, added))
            else:
                on_state("cookies_saved",
                         "窗口已结束（未检测到验证通过）；已保存 %s 个 Cookie，可在窗口内完成验证后重试"
                         % len(cookies))
            try:
                context.close()
            except Exception:
                pass
    except Exception as exc:
        on_state("error", "验证窗口异常: %s" % str(exc)[:200])
