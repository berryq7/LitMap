# LitMap v1.7 — 交接说明（给接手的 AI / 协作者）

> 一页纸看懂：这是什么、怎么改、怎么验、别踩什么坑。更细的见 `CONTRIBUTING.md`（开发/发布）、`DEPLOY.md`（部署）、`CLAUDE.md`（项目铁律，**别改它**）。

## 一句话

LitMap = 文献综述（systematic review）筛选工具。**纯前端**（`web/` → 打成单文件 `LitMap.html`，`file://` 离线可跑）+ **FastAPI + SQLite 后端**（`server/`，一个进程同时托管前端和 `/api/*`）。后端可选接入 LLM（DeepSeek 默认）做 Agent：检索式、发现方向、AI 复核提醒、主题分组命名。

## 目录

| 路径 | 是什么 |
|---|---|
| `web/js/` | 前端源码：`core.js`（纯算法，29 条 golden 靠它，尽量别动）、`store.js`、`demo.js`、`llm.js`、`api.js`、`fx.js`、`app.js`（页面/交互/渲染都在这） |
| `web/styles.css` / `index.html` / `fonts/` / `vendor/echarts.min.js` | 样式（Pink Noir 暗色默认 + 浅色）、骨架、本地字体、本地 ECharts |
| `web/tests/golden.html` | 黄金测试（29 条） |
| `web/build.py` | 打包：字体 base64 内联、`fx.js` 单独 script、ECharts 本地、无 CDN。**别改/别"简化"** |
| `server/main.py` | FastAPI `create_app()`；底部 `app = create_app()` |
| `server/routes_*.py` | 各 API：`routes_rooms`(建房/加入)、`routes_screen`(标注/揭盲/撤销揭盲)、`routes_projects`(项目/池/标准)、`routes_strategy`、`routes_map`、`routes_review`、`routes_themes`、`routes_artifacts`、`routes_export`(docx) |
| `server/*_agent.py` / `review_advisor.py` | LLM 部分：严格 JSON + 确定性 verifier + 一次自纠 + 离线回退 |
| `server/db.py` | SQLite schema，**`SCHEMA_VERSION = 3`，不要迁移** |
| `server/keyvault.py` / `llm_client.py` | key 只从 `.env`/环境变量读；硬性日额度 + 速率限制 |
| `server/report_docx.py` | python-docx 生成真 `.docx` 报告 |
| `LitMap.html` | 构建产物（约 7.1 MB，字体 base64 内联）。前端改动后要 `python3 web/build.py` 重新生成 |
| `LitMap_golden_tests.html` | 构建产物（golden 的独立版） |
| `CONTRIBUTING.md` / `DEPLOY.md` / `Dockerfile` / `.dockerignore` | 开发流程 / 上线指南 / 容器 |

## 改完必跑（改前端）

```bash
cd "<项目根>"                     # 例：…/final_project/LitMap_v1.7
python3 web/build.py              # 1) 重新打包
# 2) golden（headless Chrome，要看到 29 / 29 passed）
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --disable-gpu --no-sandbox \
  --user-data-dir=/tmp/litmap_chrome --virtual-time-budget=3000 \
  --dump-dom "file://$(pwd)/LitMap_golden_tests.html" | grep -Eo '[0-9]+ / [0-9]+ passed'
# 3) 双击 LitMap.html 冒烟：暗色默认 + 切浅色
```

改后端才需要：`.venv/bin/python -m pytest server/tests -q`（当前应 **158 passed**）。

> 环境：`.venv` 是 macOS python3.9 的 symlink；依赖在 `server/requirements.txt`（fastapi、uvicorn[standard]、python-docx、pytest、httpx）。换机器记得 `pip install -r server/requirements.txt`。

## 红线（别破）

- **`server/.env` 有真 API key**：永不提交 / 不打印 / 不进前端 / 不进镜像。已 gitignore + dockerignore，`test_no_key_leak.py` 守着。推送前 `git status` 确认没有它。
- **AI 角色边界**：AI 只做检索式、模式发现、复核提醒、分组命名。**绝不自动判定纳入/排除、不自动标注、不算人机一致率**。
- **两人 A/B 模型**、**固定最终纳入集字段**（`rec_id,title,abstract,year,journal,doi,author_keywords,final_decision,arbitration_reason`）、**不迁 schema**。
- 保留所有 DOM `id`、`data-*`、中文文案、29 条 golden 断言。
- `file://` 离线必须可用；**不引 CDN**（字体/ECharts 本地）；图标用内联 SVG。
- 别改 `CLAUDE.md`、别动 `web/build.py`。

## 当前状态

- Layer A–D 已完成、门禁全绿：Pink Noir 主题、筛选面板固定、`fx.js` 动效、**可逆揭盲**、**单人(solo)项目**、**AI 复核提醒**、**PRISMA 流程/汇总/特征表/排除表/图标墙**、**主题地图（确定性 TF-IDF 聚类 + 可改名/合并/移动 + 列表视图 + 模型命名）**、**Word .docx 导出**、**Python/R 复现图表代码**、演示数据标记、上传文件卡 + 20MB 预检。
- 最近一次门禁：**158 pytest passed / golden 29/29 / build 7,136,472 B / 0 CDN**（以你实际跑为准）。

## ⚠️ 唯一未完成的事：上线

用户把项目推到 GitHub 后，**从 GitHub Pages 打开是没有 Agent 的**——GitHub Pages 只能放静态文件，跑不了 Python 后端、存不了 key。**要让公开用户用 Agent，必须把后端部署到 Railway / Render / Fly.io**（`Dockerfile`/`.dockerignore`/`DEPLOY.md` 已备好），然后打开平台给的域名（`…railway.app` / `…onrender.com`），不是 `github.io`。

- 部署 = 连 GitHub 仓库 → 用 Dockerfile 构建 → 填环境变量（`LITMAP_API_KEY`、建议 `LITMAP_DAILY_CALL_CAP=20`、`LITMAP_DAILY_SPEND_CAP=0.20`）→ 挂 Volume 到 `/data` → 开平台域名。
- 判断是否接入后端：检索策略页右上角显示「服务器模型 · …」= 通了；「服务器未配置 Key · 离线模板」= 后端在但 key 没读到；「离线模板模式」+ 让人填 key = 你在静态页，没后端。
- 用户**还没真正在 Railway/Render 建过服务**（只 push 了 GitHub）。

## 用法提示

- 想本地测 Agent：`cd <项目根> && .venv/bin/python -m uvicorn server.main:app --host 127.0.0.1 --port 8000`，开 `http://127.0.0.1:8000`（不是 file://）。
- 读 `.env` 用程序读、**不要打印/粘贴 key**；真实 LLM 冒烟只在本机做。
