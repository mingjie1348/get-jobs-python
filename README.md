# 🍀 Get Jobs — Python 版

[![CI](https://github.com/mingjie1348/get-jobs-python/actions/workflows/ci.yml/badge.svg)](https://github.com/mingjie1348/get-jobs-python/actions/workflows/ci.yml) [![Pages](https://github.com/mingjie1348/get-jobs-python/actions/workflows/pages.yml/badge.svg)](https://mingjie1348.github.io/get-jobs-python/) `Python 3.11+`

**项目主页**：https://mingjie1348.github.io/get-jobs-python/ · **源码**：https://github.com/mingjie1348/get-jobs-python

原 Java Spring Boot 3.5 + Next.js 16 项目已**原地替换为纯 Python 实现**。
Java 版完整备份在 `../get_jobs_java_backup/`（1.5G，含源码、gradle、front、原 README）。

## 技术栈

| 层 | 原实现 | Python 版 |
| --- | --- | --- |
| HTTP 服务 | Spring Boot / Tomcat | FastAPI + uvicorn |
| 数据库 | MyBatis-Plus + SQLite JDBC | 标准库 `sqlite3` + WAL + 版本化迁移（统一 `data/getjobs.db`，8 张规范表） |
| 页面 | Next.js 16 静态导出 | Jinja2 服务端渲染 + 少量原生 JS，无 Node/构建链 |
| 浏览器自动化 | playwright-java + patchright | playwright-python + 自带 Chromium 161 |
| 任务调度 | Spring `@Async` / 线程池 | daemon 线程 + SSE 事件总线 |

## 启动

```bash
cd ~/jobs/get_jobs
./start.sh
```

从公共仓库**干净克隆**时用 `requirements.txt` 安装（fastapi、uvicorn、jinja2、
python-multipart、playwright），再执行一次 `python -m playwright install chromium`；
本地开发也可把依赖装在项目内 `.pydeps/`（`start.sh` 用 `PYTHONPATH` 加载，无需 sudo / venv）。
浏览器二进制默认在项目 `.pw-browsers/` 或 `~/.cache/ms-playwright`，由
`getjobs/worker.py` 自动定位，不需要 `PLAYWRIGHT_BROWSERS_PATH`。

所有可变状态统一放在 `data/`（可用 `GETJOBS_DATA_DIR` 环境变量改位置），该目录被
`.gitignore` 排除，**不进入公共仓库**：WAL 主库、持久化浏览器 profile、二维码预览、简历图片都在其中。
干净克隆首次启动时 `getjobs/db.py` 会自动执行 `storage.migrate()` 建库并导入 674 条公开字典，
因此 CI 与新人本地都能直接跑起来。

- API + 页面：`http://localhost:9527`
- 页面镜像：`http://localhost:6866`（同一进程，任务状态共享）
- 健康检查：`GET /api/health` → `{"service":"GetJobs","status":"UP",...}`

## 目录

```
app.py                 FastAPI 入口（挂载全部路由与静态资源）
serve.py               单进程同时监听 9527 / 6866，保证任务状态共享
start.sh               启动脚本
requirements.txt
getjobs/
  db.py                SQLite 访问层、配置/选项/Cookie/黑名单/统计
  runtime.py            任务状态、SSE、登录会话、四平台搜索 URL 与选择器
  worker.py             Chromium 启动、Cookie 注入、四平台采集/自适应选择器、持久化会话、人工验证窗口
  qrlogin.py             页面内扫码登录（BOSS 小程序码 / 智联微信二维码）与登录态轮询
  api.py                 REST API（60+ 端点，按平台路由工厂生成）
  web.py                 Jinja2 页面路由
  templates/             base/index/env_config/ai_config/platform/analysis
  static/                app.css、app.js
data/                    统一运行时数据目录（gitignore，GETJOBS_DATA_DIR 可覆盖）
  getjobs.db             WAL 主库，8 张规范表，启动时自动建/升级
  profiles/<platform>/    持久化浏览器会话；qr-preview/、resume.png
.pydeps/                 Python 依赖（本地开发，gitignore）
getjobs/storage/         存储基础：paths / connection / schema / repository / compat / options_seed.json
getjobs/db.py             兼容门面，保持 104 个 API 的旧列名与调用方式不变
.github/workflows/        CI（ci.yml）与 Pages 部署（pages.yml）
.github/scripts/          bootstrap_check.py、smoke.py（CI 自检，本地可复跑）
docs/index.html          GitHub Pages 静态项目主页
.pw-browsers/            playwright 自带 Chromium
.pw-profile/<platform>/   持久化浏览器会话（人工验证一次后长期复用）
```

## 浏览器自动化（四平台）

`getjobs/worker.py` 用 playwright-python 启动自带 Chromium（headless，
`--no-sandbox`），按各平台配置表拼真实搜索 URL（关键词取第一个、城市名查
`*_option` 表换成平台 code），注入已保存的 Cookie，然后：

1. 识别登录墙 / 人机验证（BOSS 安全验证、智联 EdgeOne Security Verification）→ `needs_login`
2. 用配置选择器数岗位卡片；若未命中，用 DOM 启发式**自适应发现**真实卡片 class
3. 逐卡片取 `inner_text`，启发式提取 岗位名 / 薪资 / 公司，`insert or ignore` 入库
4. 如实上报 `running` → `completed`（或 `needs_login` / `blocked` / `error`）

`waiting_browser` 只会在浏览器二进制或 playwright 真的缺失时出现，不再是常态。

### 平台现状

| 平台 | 结果 | 说明 |
| --- | --- | --- |
| 51job | `completed` | 26 个真实卡片入库，字段完整；已建持久化会话 |
| 猎聘 | `completed` | 40 个真实卡片入库（`jobCardPcContainer`） |
| 智联招聘 | `completed` | EdgeOne 偶发拦截；放行后自适应采集 20 条真实岗位，已建持久化会话 |
| BOSS直聘 | `needs_login` → 待人工点一次 | 极验图片点选验证码（点击按钮后「请选中下图中所有的…」），必须真人完成 |

**不硬绕验证码**：BOSS 的极验图片点选、智联的 EdgeOne 复选框都绑定 IP+UA+设备指纹，
headless/headed 切换和自动化点击都无法放行，代码一律如实上报，不做模拟点击、不伪造数据。
解法是"人工点一次 → 程序自动接续"的完整闭环：

1. `POST /api/{platform}/login` 用**持久化有头窗口**（`.pw-profile/<platform>`）打开**真实搜索/验证页**；
2. 人在 WSLg 桌面完成一次验证（BOSS 点选图片、智联勾复选框）；
3. 程序每 2 秒检测到页面放行且出现岗位卡片，**在同一浏览器会话内立即自动采集入库**
   （验证 token 绑定指纹，换 context 会再次被拦）；
4. Cookie 导出到 `cookie` 表，完整 profile 落盘；后续 `POST /api/{platform}/start` 遇到验证墙时
   会先用持久化会话重试，成功后直接 `completed`；
5. 会话状态实时推送 SSE `login` 事件，平台页「人工验证窗口」区域可见。

```bash
curl -X POST http://localhost:9527/api/boss/login          # 桌面弹出 Chrome 验证窗口
# 在窗口里完成极验图片点选，程序自动采集并把任务状态推到 completed
curl http://localhost:9527/api/boss/login-status          # idle/waiting_user/verified/completed
curl -X POST http://localhost:9527/api/boss/login-finish  # 手动结束并保存（可选）
```

窗口默认等待 300 秒；超时或没人在场时重新 POST 即可。
`GET /api/playwright/status` 的 `verification_profiles` 显示各平台会话是否已建立。

Cookie 也可直接存：`POST /api/{platform}/save-cookie`，值支持 playwright
JSON 数组或 `k=v; k=v` 字符串。

### 页面内扫码登录（BOSS / 智联）

在 `/boss/`、`/zhilian/` 平台的「扫码登录（页面内）」区域点「获取二维码」，即可**在管理页里直接扫码登录**，无需弹 WSLg 窗口：

| 平台 | 二维码来源 | 轮询接口 |
| --- | --- | --- |
| BOSS直聘 | `POST /wapi/zppassport/captcha/randkey` → `GET /wapi/zppassport/qrcode/getMpCode`（微信小程序码） | `/wapi/zppassport/qrcode/scanByMp`、`loginConfirm` |
| 智联招聘 | `GET /napi/wechat-qrcode`（微信二维码，扫码关注公众号） | `/napi/wechat-qrcode-login`（`code=102004` 为未验证） |

`getjobs/qrlogin.py` 用一个后台浏览器会话调用**平台自己的**接口：拿到二维码图片后经浏览器上下文下载并转 base64（按 magic bytes 修正 mime）返回页面；每 2 秒轮询官方登录状态接口；检测到登录成功后把 `context.cookies()` 导出到 `cookie` 表，采集任务会自动注入复用。二维码有效期 BOSS 约 180 秒、智联 600 秒，过期后重新点「获取二维码」即可。**二维码与确认均来自平台自身，必须由真人用手机扫码，不伪造登录态。**

```bash
curl -X POST http://localhost:9527/api/boss/qr-login          # 获取二维码（返回 state/message）
curl       http://localhost:9527/api/boss/qr-login          # 查状态与 qr_base64（页面自动轮询）
curl -X POST http://localhost:9527/api/boss/qr-login/cancel  # 取消会话
```
状态：`idle → starting → ready → scanned → logged_in`，或 `expired / error / cancelled`；SSE 推送 `qrlogin` 事件。

### 自检接口

- `GET /api/playwright/status` → 浏览器路径、headless、四平台任务状态、登录会话
- `GET /api/playwright/probe?platform=liepin` → 打开四平台（或指定平台）搜索页，返回真实
  `http_status` / `final_url` / `title` / `login_wall` / `cards` / `selector_used`；
  加 `&persistent=true` 时，已建会话的平台改用 `.pw-profile` 复用同一指纹与 Cookie
- `GET /api/playwright/test-navigate?url=...` → 真实导航测试
- `GET /api/playwright/diagnose`、`/api/playwright/fingerprint`

## API 约定

统一响应 `{"success": true, "data": ..., "message": "ok"}`；`/api/health` 保持原样。
主要分组：`/api/config`、`/api/cookie`、`/api/ai`、`/api/boss/config`、
`/api/{boss|liepin|51job|zhilian}/*`、`/api/playwright/*`、`/api/jobs/login-status/stream`。
平台端点包含 config / options / cookie / login-status / login / login-finish /
qr-login(GET/POST) / qr-login/cancel / start / stop / status / stats / list / reload / health / stream（SSE）。

## 存储基础

早期版本直接复用 Java 版遗留的 18 张表（每个平台一套近乎重复的 config / data / option），
每次查询新建连接、没有 WAL、没有迁移版本。重设计后统一为：

| 层 | 文件 | 职责 |
| --- | --- | --- |
| 路径 | `storage/paths.py` | 唯一的可变数据根目录 `data/`（`GETJOBS_DATA_DIR` 可覆盖），派生 db / profiles / qr / resume |
| 连接 | `storage/connection.py` | 每线程一个 WAL 连接、`busy_timeout=30s`、外键开启、`transaction()` 显式提交/回滚 |
| 迁移 | `storage/schema.py` | `PRAGMA user_version` 版本化幂等迁移、`schema_meta` 记录；v2 共 8 张规范表 |
| 字典 | `storage/options_seed.json` | 674 条公开城市/薪资/行业代码，随仓库分发，干净 clone 即可用 |
| 仓储 | `storage/repository.py` | 所有读写入口，`jobs` 为唯一岗位表，平台专有字段存 `raw` JSON |
| 兼容 | `storage/compat.py` + `db.py` | 旧逻辑表名/列清单映射，**104 个 HTTP 端点与响应列形状不变** |

规范表：`jobs`(platform + 统一字段 + raw)、`platform_config`、`platform_option`、
`config`、`cookie`、`ai`、`blacklist`、`schema_meta`。`jobs` 以 `(platform, job_key)` 去重，
`list_data()` 会把统一行还原成各平台原有的列名，`stats()` 按 `platform` 聚合，
因此 `worker.py` 只改为调用 `db.insert_job()` / `db.find_option_code()`，不再拼 SQL 表名。

```bash
curl http://localhost:9527/api/playwright/diagnose   # 可见 tables / 浏览器状态
python -c "from getjobs import db; print(db.storage_info())"  # 版本、WAL、表清单
```

旧库已备份在 `~/jobs/storage_backup/getjobs_legacy_20261220.db`（216K），
当前 `data/` 为按新 schema 重建的空库，仅含结构与公开字典。

## CI 与项目主页

`.github/workflows/ci.yml`：push / PR 到 `main`、`workflow_dispatch` 触发，
`contents: read` 最小权限，同 ref 自动取消重复运行，Python 3.11 / 3.12 / 3.13 矩阵 + pip 缓存。
每次运行依次做：

1. `compileall` 全量语法检查，安装 `requirements.txt`；
2. `bootstrap_check.py` 验证**无 data 目录**的干净环境能自动建库：schema v2、WAL、8 张规范表、674 条公开字典；
3. 后台启动 `serve.py`（`PORT_API/PORT_WEB` 默认 9527/6866），`smoke.py` 等待就绪后
   自检 **27 个端点**：health / version / config / playwright status、四平台
   status·stats·login-status、两个 qr-login、OpenAPI（104 路径）、6 个页面、静态资源；
4. 失败时上传服务日志 artifact。smoke 只用标准库、不访问任何外部招聘站点，稳定且快。

`.github/workflows/pages.yml`：`docs/**` 变更或手动触发时用官方
`configure-pages` / `upload-pages-artifact` / `deploy-pages` 部署静态主页，
`concurrency: pages` 不取消进行中的部署。

本地复现（与 CI 完全一致，不联网）：

```bash
python -m compileall -q app.py serve.py getjobs .github/scripts
python .github/scripts/bootstrap_check.py
python serve.py &
python .github/scripts/smoke.py http://localhost:9527
```

## 已知限制

- 平台反爬细节（打招呼、图片简历、AI 匹配、自动投递）未逐行复刻 Java 版 15,000 行逻辑；
  当前实现是**真实采集 + 落库**，不是自动投递，不会伪造投递结果。
- 猎聘会检测自定义 User-Agent 并把页面清空成 `about:blank`，因此 worker 保留浏览器
  自带 UA；有头登录窗口同理。
- 页面交互所需的极少量原生 JS 位于 `getjobs/static/app.js`；不存在 npm / node_modules / Next.js 构建链。
