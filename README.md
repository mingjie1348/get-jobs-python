# 🍀 Get Jobs — Python 版

原 Java Spring Boot 3.5 + Next.js 16 项目已**原地替换为纯 Python 实现**。
Java 版完整备份在 `../get_jobs_java_backup/`（1.5G，含源码、gradle、front、原 README）。

## 技术栈

| 层 | 原实现 | Python 版 |
| --- | --- | --- |
| HTTP 服务 | Spring Boot / Tomcat | FastAPI + uvicorn |
| 数据库 | MyBatis-Plus + SQLite JDBC | 标准库 `sqlite3`（复用同一个 `db/getjobs.db`） |
| 页面 | Next.js 16 静态导出 | Jinja2 服务端渲染 + 少量原生 JS，无 Node/构建链 |
| 浏览器自动化 | playwright-java + patchright | playwright-python + 自带 Chromium 161 |
| 任务调度 | Spring `@Async` / 线程池 | daemon 线程 + SSE 事件总线 |

## 启动

```bash
cd ~/jobs/get_jobs
./start.sh
```

依赖已装在项目内 `.pydeps/`（用 `PYTHONPATH` 加载，无需 sudo / venv）：
fastapi、uvicorn、jinja2、python-multipart、playwright。浏览器二进制在
`.pw-browsers/`（Chrome for Testing 161 + headless shell + ffmpeg，约 550MB），
由 `getjobs/worker.py` 按项目路径自动定位，不需要 `PLAYWRIGHT_BROWSERS_PATH`。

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
db/getjobs.db            原库，17 张表数据保留
.pydeps/                 Python 依赖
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

## 已知限制

- 平台反爬细节（打招呼、图片简历、AI 匹配、自动投递）未逐行复刻 Java 版 15,000 行逻辑；
  当前实现是**真实采集 + 落库**，不是自动投递，不会伪造投递结果。
- 猎聘会检测自定义 User-Agent 并把页面清空成 `about:blank`，因此 worker 保留浏览器
  自带 UA；有头登录窗口同理。
- 页面交互所需的极少量原生 JS 位于 `getjobs/static/app.js`；不存在 npm / node_modules / Next.js 构建链。
