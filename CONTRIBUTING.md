# LitMap 开发与发布指南

> 给自己（和协作者）的速查手册：怎么改 UI/UX、怎么验证、怎么推 GitHub。省得每次翻聊天记录。

## 一、开源 / 推送（GitHub）

```bash
cd "/Users/annie/Desktop/人工智能导论/final_project/LitMap_v1.7"

# 1. 初始化（只做一次）
git init

# 2. 加入并检查
git add .
git status              # ⚠️ 确认列表里【没有】server/.env；有就停下，别强推

# 3. 提交
git commit -m "Open-source LitMap v1.7"
```

GitHub 网页：`+` → `New repository` → 名字 `LitMap` → **不要**勾 README → 创建。

```bash
# 4. 关联并推送
git branch -M main
git remote add origin https://github.com/<你的用户名>/LitMap.git
git push -u origin main
```

以后每次改完提交就三句：`git add .` → `git commit -m "说明"` → `git push`。

## 二、UI/UX 改动流程

### 改哪里（文件地图）

| 想改什么 | 改哪个文件 |
|---|---|
| 颜色/主题/间距/字体/暗色浅色 | `web/styles.css` |
| 页面结构、按钮、文案、交互逻辑 | `web/js/app.js` |
| 动效（过渡/FLIP/拖拽） | `web/js/fx.js` |
| 布局骨架/脚本引入顺序 | `web/index.html` |
| **纯算法（Kappa/解析/检索式）** | `web/js/core.js`（**尽量别动，29 条 golden 靠它**） |

主题色在 `styles.css` 里 `:root[data-palette]` / `:root[data-skin]`（Pink Noir 暗色默认 + 浅色切换）。

### 每次改完，必做三步

```bash
cd "/Users/annie/Desktop/人工智能导论/final_project/LitMap_v1.7"

# 1. 重新打包（把 web/ 打进单文件 LitMap.html）
python3 web/build.py

# 2. 跑黄金测试（headless Chrome，应显示 29 / 29）
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --disable-gpu --no-sandbox --user-data-dir=/tmp/litmap_chrome --virtual-time-budget=3000 --dump-dom "file://$(pwd)/LitMap_golden_tests.html" | grep -Eo '[0-9]+ / [0-9]+ passed'
```

3. 双击 `LitMap.html` 用 Chrome 打开 → 看暗色默认 + 点右下角切浅色 → 正常即通过。

### 只改了后端（server/*.py）才需要

```bash
.venv/bin/python -m pytest server/tests -q
```

## 三、硬性红线（改 UI 时别踩）

- **不引 CDN**（`<script src="https://…">` / `<link href="https://…">` 都不行），字体/ECharts 必须本地。
- 保留所有 `id`、`data-*` 属性、中文文案、`file://` 离线可用。
- 别改 `web/build.py`、`CLAUDE.md`；别碰 `server/.env`（真 key）。
- 图标用内联 SVG，不加新图片文件。

## 四、提交前确认

golden 29/29 ✓、`python3 web/build.py` 无报错 ✓、`file://` 冒烟 ✓、无 CDN ✓

然后 `git add . && git commit -m "…" && git push`。
