# LitMap 版本说明

> 当前目录版本：**v1.2**（FastAPI 后端 + 主题化 UI 合并验证版，2026-12-24）
> 原 `LitMap_v1.0` 完整保留，未改动。
> 项目：人工智能导论期末项目 · 文献筛选辅助网页工具

## v1.2（2026-12-24）— 合并与联调版
- 在 `LitMap_v1.0`（Phase 2B 全量：FastAPI + SQLite 邀请码双角色盲筛 + 托管 Key + Agent + 文献地图）基础上，合并主题化前端源码（`web/index.html`、`web/styles.css`、`web/js/app.js`），重新 `python3 web/build.py` 生成 `LitMap.html`。
- 三套配色（撞色/黑白粉/淡紫，默认撞色）、🔒 换内联 SVG 图标、导航完成态与页面切换动画、文案润色；`server/`、`.env`、29 条 golden、131 pytest 全部保留。
- 启动：`.venv/bin/uvicorn server.main:app --host 127.0.0.1 --port 8000`，浏览器开 `http://127.0.0.1:8000` 即用邀请码协作与 Agent；双击 `LitMap.html`（`file://`）仍为离线单机版。
- 门禁：29/29 golden、131 pytest、build.py OK、无 CDN 外链、真实 Key 仅存 `server/.env`。此版用于验证 Agent 效果，UI 仍将再改。

## 一、版本号怎么读

| 版本 | 技术栈 | 说明 | 状态 |
| --- | --- | --- | --- |
| `litmap_v0.1` | Python + Streamlit | 早期原型（团队原有） | 历史存档，不使用 |
| `litmap_v0.2` | Python + Streamlit | 旧参考实现，写死了「咖啡×鸟类」判断分支 | 保留作测试标准，不作为交付 |
| **`LitMap_v1.0.2`** | **JavaScript + HTML + CSS（纯前端）** | **当前正式交付版**，双击 `LitMap.html` 即开 | **本目录，正在使用** |

### 修订记录
- **v1.0.2（2026-12-23）**：校正 WoS 检索式规范为官方标准「**一个 `TS=` + 外层双括号**」`TS=((A OR B) AND (C OR D))`——prompt 示例、离线模板、`checkTsSyntax` 均改为默认产出双括号形式，同时兼容「每组重复 `TS=`」写法（仍拒绝第二组裸括号）；黄金用例增至 29 条，全部通过。并补齐全新 `README.md`（旧 README 属于 v0.2 Python 版，已严重过时）。
- **v1.0.1（2026-12-23）**：修复 WoS 检索式生成规范第一版——prompt 示例、离线模板、`checkTsSyntax` 改为「每个 AND/OR 组重复 `TS=` 字段标签 + 核心词加 `*` 截词」（26/26 通过）。起因：DeepSeek 照抄旧示例生成了第二组缺 `TS=`、全引号无截词的检索式。此版的「每组重复 TS=」在 v1.0.2 中调整为兼容写法，默认改为双括号标准。

一句话：**v1.0 是完全重写的新版本，不是 v0.2 的补丁**。v0.1 / v0.2 是 Python 旧版，只留作参考；现在组员、演示、上传 GitHub 都用本目录 `LitMap_v1.0`。

## 二、本目录文件清单（v1.0）

| 文件 | 作用 | 给谁用 |
| --- | --- | --- |
| `LitMap.html` | **单文件成品**，CSS/JS/逻辑全内联，双击即开 | 组员、演示、直接运行（用这个） |
| `LitMap_golden_tests.html` | 29 条黄金自检用例，浏览器打开即跑 | 验收、答辩展示 |
| `README.md` | 项目介绍与使用说明 | 组员、老师、GitHub 首页 |
| `SPEC_zh.md` | 中文规格 | 团队对齐 |
| `SPEC_en.md` | 英文压缩版 build brief | 喂给 Claude 省 token |
| `团队同步_版本调整说明.md` / `.docx` | 版本调整同步文档 | 转发组员 |
| `VERSION.md` | 本文件 | 版本说明 |
| `web/` | 分模块源码（见下） | 开发、上传 GitHub |

`web/` 目录（改功能时编辑这里，再重新打包）：

```
web/
├── index.html, styles.css
├── js/core.js   纯逻辑：WoS 解析/去重/高亮/Kappa/TS 检查/CSV 导出
├── js/store.js  localStorage 持久化与 JSON 备份
├── js/llm.js    可选大模型接入（默认离线）
├── js/demo.js   12 条虚构演示数据
├── js/app.js    8 页路由与全部交互
├── tests/golden.html  黄金用例源码
└── build.py     打包脚本：把 web/ 合成 LitMap.html
```

## 三、怎么用

1. **运行**：双击 `LitMap.html`，无需 Python、无需装依赖、无需起服务器。
2. **改源码后重新打包**：编辑 `web/` 下文件，运行 `python3 web/build.py`，重新生成 `LitMap.html`。
   （`build.py` 是唯一用到 Python 的地方，只是构建工具，不是应用本体。）
3. **上传 GitHub**：上传整个 `LitMap_v1.0` 目录即可；不含密钥、不含真实文献数据。

## 四、验证情况（v1.0.2）

- 29/29 黄金用例通过，Kappa 等期望值对齐旧版 Python 参考实现
- 单文件 `file://` 双击打开渲染正常，无 JS 报错
- 大模型 CORS 链路已实测通畅（DeepSeek / 通义 / Kimi / OpenAI 支持浏览器直连，无需后端）
