<div align="center">

# LitMap

**穿过文献林地，把沿途拾起的绘成地图。**

系统综述 / 证据地图工作台
从检索式到 PRISMA 文献地图，八步走完一次可复核的文献综述

[![Live Demo · Railway](https://img.shields.io/badge/live%20demo-Railway%20%2B%20Agents-a3b14e?style=flat-square)](https://litmap777.up.railway.app)
[![Single file](https://img.shields.io/badge/single%20file-LitMap.html%20%C2%B7%20double%20click-a3b14e?style=flat-square)](./LitMap.html)
[![Golden tests](https://img.shields.io/badge/golden%20tests-29%2F29%20passed-a3b14e?style=flat-square)](./LitMap_golden_tests.html)
[![pytest](https://img.shields.io/badge/pytest-158%20passed-a3b14e?style=flat-square)](./server/tests)

<img src="docs/shots/home.webp" alt="LitMap 首页：橄榄纸本与四张插画卡堆" width="860" height="896" loading="eager" decoding="async" fetchpriority="high">

</div>

---

## 它是什么

读文献最繁琐的不是阅读的过程，而是**把散落在 Excel、Word 和聊天记录里的判断，整理成一条能复核的证据链**。

LitMap 把这条链路收进一个网页里：

> 构思检索式 → 导入文献池 → 配置筛选标准 → 双人独立盲筛 → 一致性校验与仲裁 → 结果导出 → 文献地图

每一步都留痕、可回溯、可导出。**不装环境**：一个 `LitMap.html` 双击就能用。

## 界面

<table>
  <tr>
    <td><img src="docs/shots/screen.webp" alt="文献筛选" width="420" height="292" loading="eager" decoding="async"></td>
    <td><img src="docs/shots/map.webp" alt="文献地图" width="420" height="292" loading="eager" decoding="async"></td>
  </tr>
  <tr align="center">
    <td>文献筛选 · 逐篇决策</td>
    <td>文献地图 · PRISMA 与主题地图</td>
  </tr>
  <tr>
    <td><img src="docs/shots/query.webp" alt="检索策略" width="420" height="292" loading="eager" decoding="async"></td>
    <td><img src="docs/shots/validate.webp" alt="一致性校验" width="420" height="292" loading="eager" decoding="async"></td>
  </tr>
  <tr align="center">
    <td>检索策略 · WoS TS 检索式</td>
    <td>一致性校验 · Kappa 与仲裁</td>
  </tr>
</table>

## 一次综述，八步成图

| # | 步骤 | 你会得到 |
|---|---|---|
| 1 | **检索策略** | 研究问题 → 核心概念 / 同义词 / 可直接粘贴进 WoS 的 `TS=` 检索式（附语法检查） |
| 2 | **导入文献池** | 支持 WoS「纯文本·全记录」`.txt` 与 CSV；DOI + 标题去重、缺摘要统计、记录池指纹 |
| 3 | **筛选标准** | 自定义纳入 / 排除标准与高亮词，判定固定为「纳入 / 排除 / 存疑」 |
| 4 | **文献筛选** | 标题摘要按关键词高亮，点 DOI 跳原文；`I / E / U` 快捷键，自动保存 |
| 5 | **复核分歧**（可选） | 一致率、三分类 Kappa、混淆矩阵、逐条仲裁并留痕 |
| 6 | **结果导出** | 汇总 CSV、Word 报告、图表复现代码（Python / R）、数据 CSV |
| 7 | **文献地图** | PRISMA 2020 流程图、年份分布、关键词命中、主题地图、共现网络 |
| 8 | **研究方向报告** | DOI 校验过的研究缺口 / 方向建议，每条带原文引文凭据 |

### 三条设计原则

1. **AI 只当顾问，不判定纳入与否。** 全站只有两处让大模型参与：「把研究问题拆成检索策略」和「文献地图上的方向建议」。每一条「纳入 / 排除 / 存疑」都由人点击产生。
2. **不写死任何学科逻辑。** 标准、高亮词、排除理由全部由用户自定义，不是某个固定题目的套路。
3. **默认离线可跑，大模型是可选增强。** 离线时用确定性模板，整条流程无网络也能完整演示；Railway 在线版由服务端托管模型 Key，可直接使用检索策略和文献发现 Agent。

## 橄榄纸本 · field notes

深橄榄底色、等高线背景、手帐拼贴。

- **Hero 卡堆**：四张插画卡，点谁谁到最上层；按住最上面那张左右拖拽，可以把它甩到牌堆后面，带 spring 回弹
- **3D 视差**：鼠标在插画上移动，四张卡按各自深度倾斜
- **手帐细节**：和纸胶带 hover 翘边、卡片顶部撕纸纤维、完成步骤盖一枚火漆印、LitText 手写边注
- **等高线**：铺满整页，随文档高度延伸
- **没有 CDN**：字体、ECharts 全部本地内联，`file://` 离线照常
- 所有动效只碰 `transform / opacity`，并尊重 `prefers-reduced-motion`

## 三种使用方式

### A · 本地零安装

```
双击 LitMap.html
```

没有服务器、没有依赖、没有网络。数据存在 `localStorage`，刷新 / 重开自动恢复。

### B · Railway 完整在线版（含 Agent）

**https://litmap777.up.railway.app**

直接打开即可使用部署在 Railway 上的完整版，包括邀请码双角色盲筛、检索策略 Agent、文献地图 Discovery Agent 和服务器托管的模型 Key。无需自己配置 API Key。

GitHub Pages 的 [静态演示版](https://berryq7.github.io/LitMap/) 仍可用于本地式单人体验；它不连接 Railway 后端，不包含在线协作和 Agent。

### C · 自行部署 — FastAPI + SQLite

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r server/requirements.txt
.venv/bin/uvicorn server.main:app --host 127.0.0.1 --port 8000
# 打开 http://127.0.0.1:8000
```

自行部署可启用：**邀请码双角色盲筛**（服务器保证盲性）、托管 API Key、**检索策略 Agent**、**文献地图 Discovery Agent**、生态学预设包、Word 报告。

或者 Docker：

```bash
docker build -t litmap .
docker run -d -p 8000:8000 -e LITMAP_API_KEY=<your-api-key> -v litmap_data:/data litmap
```

已配好 Dockerfile / Railway / Render / Fly.io，详见 [`DEPLOY.md`](./DEPLOY.md)。

### 环境变量（可选）

| 变量 | 说明 |
|---|---|
| `LITMAP_API_KEY` | 服务端托管的大模型 Key（永不进前端） |
| `LITMAP_LLM_PROVIDER` | `deepseek`（默认）/ `qwen` / `kimi` / `custom` |
| `LITMAP_DAILY_CALL_CAP` / `LITMAP_DAILY_SPEND_CAP` | 日额度保险丝（默认 50 次 / $0.50） |
| `LITMAP_RATE_PER_MINUTE` | 每分钟调用上限（默认 6） |
| `LITMAP_DB_PATH` | SQLite 路径（Docker 默认 `/data/litmap.db`） |

> Railway 在线版的共享 API Key 由服务端托管。自行部署时，API Key 只放在服务端环境变量或本地 `server/.env`，不写入前端、`localStorage` 或导出文件。

## 架构

```
web/  ──python3 web/build.py──▶  LitMap.html   （字体 / JS / ECharts 全内联，零 CDN）
                                   │
                                   ├─ 纯静态：file:// / GitHub Pages（离线/单人）
                                   └─ Railway 或自托管 FastAPI ─ SQLite + Agent
```

- **前端**：原生 HTML + CSS + JS，没有框架、没有构建链
- **后端**：FastAPI + SQLite，单进程同端口托管静态前端与 `/api/*`
- **打包**：`web/build.py` 把 CSS / JS / 字体 / ECharts 内联成单文件
- **测试**：`web/tests/golden.html`（29 条黄金用例）+ `server/tests`（158 pytest）

```bash
python3 web/build.py                     # 重新生成 LitMap.html
pytest server/tests -q                   # 158 passed
# 打开 LitMap_golden_tests.html         # 29 / 29 passed
```

## 目录速览

| 路径 | 说明 |
|---|---|
| `LitMap.html` | 单文件成品，双击即开 |
| `LitMap_golden_tests.html` | 29 条黄金自检，浏览器打开即跑 |
| `web/` | 源码：`js/core.js`（纯算法）、`app.js`（页面与交互）、`styles.css`、`build.py` |
| `server/` | FastAPI 后端：盲筛 / Kappa / Agent / 文献地图 / Word 报告 |
| `docs/shots/` | README 截图 |
| `DEPLOY.md` · `CONTRIBUTING.md` · `HANDOVER.md` | 部署 / 开发 / 交接 |

## 已知边界

- 暂不支持 RIS 解析（导入时会提示改用 WoS「纯文本·全记录」）
- 纯前端模式用 `localStorage`（约 5MB），上千条记录建议走服务器版
- 双人盲筛在「同一浏览器」时靠界面隔离；严格隔离请两人各用各的浏览器 + 导出标签合并，或直接用服务器房间
- GitHub Pages 只放静态前端；在线协作和 Agent 通过 Railway 完整版或自行部署的服务器使用

---

<div align="center">

**Forage through the noise. Map what matters.**

你只管读，剩下的路它都记着。(・ω・)ノ

</div>
