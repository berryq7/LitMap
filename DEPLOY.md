# 部署上线（公开用户用 Agent）

LitMap = 一个 FastAPI 进程，同时托管前端（`LitMap.html`）和后端（`/api/*`）。部署就是把这个进程放到公网服务器上，API key 放服务器环境变量（**永不进仓库/镜像/前端**）。

## 一、环境变量（在部署平台「Secrets/环境变量」里填）

| 变量 | 必填 | 说明 |
|---|---|---|
| `LITMAP_API_KEY` | ✅ | 你的 DeepSeek/Qwen/Kimi key |
| `LITMAP_LLM_PROVIDER` | 可选 | `deepseek`(默认) / `qwen` / `kimi` / `custom` |
| `LITMAP_LLM_MODEL` | 可选 | 覆盖默认模型名 |
| `LITMAP_LLM_BASE_URL` | 可选 | 覆盖默认端点（`custom` 必填） |
| `LITMAP_DAILY_CALL_CAP` | 强烈建议 | 每日调用上限，默认 50。**公开部署建议调到 20 或更小** |
| `LITMAP_DAILY_SPEND_CAP` | 强烈建议 | 每日花费上限（美元），默认 0.50。**建议 0.20 或更小** |
| `LITMAP_RATE_PER_MINUTE` | 建议 | 每分钟调用上限，默认 6 |
| `LITMAP_DB_PATH` | 建议 | SQLite 路径；Docker 里已设 `/data/litmap.db` |

> 环境变量优先级 > `server/.env` 文件。线上部署**只填环境变量，不要放 `.env` 文件**。

## 二、用 Docker 部署（推荐，一次写好处处能跑）

```bash
# 本地构建镜像
docker build -t litmap .

# 本地试跑（挂一个卷存数据库；key 用环境变量传）
docker run -d -p 8000:8000 \
  -e LITMAP_API_KEY=sk-你的key \
  -e LITMAP_DAILY_CALL_CAP=20 \
  -e LITMAP_DAILY_SPEND_CAP=0.20 \
  -v litmap_data:/data \
  litmap
```

浏览器打开 `http://localhost:8000` 即可。

## 三、平台三选一（都是「连 GitHub 仓库 → 填环境变量 → 自动构建」）

| 平台 | 说明 |
|---|---|
| **Railway** | 最简单。连仓库 → 会自动识别 Dockerfile → 填 Secrets → 加一个 Volume 挂到 `/data` |
| **Render** | 建 Web Service（Docker）→ 填环境变量 → 加持久 Disk 挂到 `/data` |
| **Fly.io** | `fly launch`（会读 Dockerfile）→ `fly secrets set LITMAP_API_KEY=…` → 加 volume |

三者的启动端口都用 `$PORT`（Dockerfile 已写好 `${PORT:-8000}`，本地 8000、平台自动注入）。

## 四、安全红线（公开部署必读）

1. **key 只放平台环境变量**，绝不写进 `.env` 提交、不写进 Dockerfile、不写进前端。`.dockerignore` 已排除 `.env`。
2. **额度调小**：公开后任何人创建项目都会花你的钱，`DAILY_CALL_CAP`/`DAILY_SPEND_CAP` 是你的保险丝，务必设小。
3. **单 worker**：rate limiter 是内存态的，别开多进程/多副本（uvicorn 默认 1 worker 就对了）。
4. **持久卷**：SQLite 在 `/data`，不挂卷重启会丢数据。

## 五、GitHub Pages 的定位

GitHub Pages 只能放静态前端，跑不了后端、也存不了 key。它适合当「离线版演示」（单机筛选/PRISMA/图表/主题地图/复现代码），**Agent 功能必须走上面的服务器部署**。
