"""Server-rendered management UI (Jinja2, no Node/Next.js build chain)."""
from __future__ import annotations

import os

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import db, runtime

BASE = os.path.dirname(os.path.abspath(__file__))
templates = Jinja2Templates(directory=os.path.join(BASE, "templates"))
static_dir = os.path.join(BASE, "static")

NAV = [
    ("/", "仪表盘"),
    ("/env-config/", "环境配置"),
    ("/ai-config/", "AI 配置"),
    ("/boss/", "Boss 直聘"),
    ("/liepin/", "猎聘"),
    ("/51job/", "51job"),
    ("/zhilian/", "智联招聘"),
]

web = APIRouter()


def render(request: Request, template: str, **ctx):
    return templates.TemplateResponse(request, template, {
        "nav": NAV, "platforms": db.PLATFORMS,
        "version": "3.0.0-py", **ctx,
    })


@web.get("/", response_class=HTMLResponse)
def index(request: Request):
    return render(request, "index.html", title="仪表盘",
                  tasks=runtime.state(), health=runtime.browser_status(),
                  stats={p: db.stats(p) for p in db.PLATFORMS})


@web.get("/env-config/", response_class=HTMLResponse)
def env_config(request: Request):
    return render(request, "env_config.html", title="环境配置", kv=db.all_kv())


@web.get("/ai-config/", response_class=HTMLResponse)
def ai_config(request: Request):
    return render(request, "ai_config.html", title="AI 配置", ai=db.ai_config() or {})


def platform_page(request: Request, platform: str):
    cfg = db.config_row(db.CONFIG_TABLES[platform]) or {}
    return render(request, "platform.html", title="%s 配置" % platform,
                  platform=platform, cfg=cfg, cookie=db.cookie(platform) or {},
                  status=runtime.state(platform), stats=db.stats(platform),
                  option_types=db.option_types(platform),
                  jobs=db.list_data(platform, 20))


@web.get("/boss/", response_class=HTMLResponse)
def boss(request: Request):
    return platform_page(request, "boss")


@web.get("/liepin/", response_class=HTMLResponse)
def liepin(request: Request):
    return platform_page(request, "liepin")


@web.get("/51job/", response_class=HTMLResponse)
def job51(request: Request):
    return platform_page(request, "51job")


@web.get("/zhilian/", response_class=HTMLResponse)
def zhilian(request: Request):
    return platform_page(request, "zhilian")


@web.get("/{platform}/analysis/", response_class=HTMLResponse)
def analysis(request: Request, platform: str):
    if platform not in db.PLATFORMS:
        return HTMLResponse("未知平台", status_code=404)
    return render(request, "analysis.html", title="%s 数据分析" % platform,
                  platform=platform, stats=db.stats(platform),
                  jobs=db.list_data(platform, 100), blacklist=db.blacklist())


def mount_static(app):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")
