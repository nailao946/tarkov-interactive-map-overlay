# AGENTS.md — 给后续 AI / 维护者的必读说明

> ⚠️ **改完必须上传 GitHub。** 任何对代码、资源、数据或文档的修改，最后一步都要 `git commit` 并 `git push` 到下面的仓库，否则线上不会更新。

## 仓库信息

| 项 | 值 |
|---|---|
| GitHub 仓库 | https://github.com/nailao946/tarkov-interactive-map-overlay |
| 默认分支 | `main` |
| 本机目录 | `C:\Users\admin\Desktop\tkF\tarkov-map-app`（就是本目录，已初始化 git） |
| remote | `origin` → `https://github.com/nailao946/tarkov-interactive-map-overlay.git` |
| 认证 | 本机 Git Credential Manager 已保存 `nailao946` 的 GitHub 凭据；**不要改用 SSH**（本机 SSH key 只对 ME 仓库有权限） |

## 改完后必须执行（上传 GitHub）

```powershell
git add -A
git commit -m "feat/fix/docs: 简述本次改动"
git push origin main
```

- 若 push 被拒（non-fast-forward）：先 `git pull --rebase origin main` 再 push；**禁止 force push**。
- 若凭据没自动带上：`git -c credential.helper=manager push origin main`。
- 提交前用 `git status --short` 确认没有把下面「禁止提交」的文件带进去；推送后确认 `git status` 干净、`git log origin/main -1` 是本次提交。
- Git 提交身份（仓库本地已配置）：`nailao946 <1499964238@qq.com>`。

## 禁止提交（已写在 `.gitignore`）

- `/config.json`、`/floor_calib.json`：本机路径/配置，运行时自动生成
- `/imgcache/`：官网图片缓存（100MB+，可自动重新下载）
- `/Project/build/`、`/Project/dist/`、`/Project/__pycache__/`、`*.pyc`：构建产物
- `*.exe`（含根目录 `TarkovMap.exe`）：单文件 70MB，不进 git，见下方「EXE 发布」
- `.workbuddy/`、`AItool/_backup_*/`：本地助手记忆与旧备份

## 项目速览

- 平台：Windows 10/11；Python 3.10+ + Pillow（唯一第三方依赖）；主界面用系统 Edge 的 app 模式打开。
- 源码运行：`cd Project; python app.py`（桌面窗口）或 `python app.py --web`（浏览器模式 http://127.0.0.1:8787）。
- 关键文件：
  - `Project/app.py`：HTTP 服务、日志监听（自动切图/进图检测）、定位、楼层判定、热键、进程管理
  - `Project/minimap_overlay.py`：真透明分层小地图（Win32 `UpdateLayeredWindow` + Pillow）
  - `Project/boss_monitor.py`：首领刷新日志解析
  - `Project/static/`：前端（`index.html` / `app.js` / `style.css` / `floating.html`）
  - `Project/data/`、`Project/assets/`：地图、校准、任务、首领、物资点位、图标、SVG
  - `AItool/`：调试与数据生成脚本（`test_boss_parity.py`、`preview_minimap.py`、`stress_minimap.py`、`build_loot_data.py` 等）
- 只读游戏文件，不读内存不注入；不要引入会修改游戏文件或注入进程的功能。

## 打包与发布 EXE

- 打包：`Project\build.bat` 或 `cd Project; python -m PyInstaller --noconfirm --clean TarkovMap.spec`，产物复制为根目录 `TarkovMap.exe`（不入 git）。
- 发布：把新版 exe 上传到 GitHub Releases（当前 `v1.0.0` 的 asset 名为 `TarkovMap.exe`，下载链接 `https://github.com/nailao946/tarkov-interactive-map-overlay/releases/latest` 保持不变）。本机没有 `gh`，可用存好的凭据调 API（PowerShell）：

```powershell
$in = "protocol=https`nhost=github.com`n`n"
$out = $in | & "C:\Program Files\Git\mingw64\bin\git-credential-manager.exe" get
$tok = (($out | Where-Object { $_ -like "password=*" }) -replace "password=", "")
$h = @{ Authorization = "Bearer $tok"; "User-Agent" = "nailao946"; Accept = "application/vnd.github+json" }
$rel = Invoke-RestMethod -Headers $h -Uri "https://api.github.com/repos/nailao946/tarkov-interactive-map-overlay/releases/tags/v1.0.0"
# 删除旧 asset（先查 id）：GET .../releases/$($rel.id)/assets
# 上传新 asset：
Invoke-RestMethod -Method Post -Headers $h -ContentType "application/octet-stream" `
  -Uri "https://uploads.github.com/repos/nailao946/tarkov-interactive-map-overlay/releases/$($rel.id)/assets?name=TarkovMap.exe" `
  -InFile "C:\Users\admin\Desktop\tkF\tarkov-map-app\TarkovMap.exe" -TimeoutSec 260
```

（token 不要打印、不要写进任何文件。）

## 文档规则（必须保持）

- `README.md` 是**英文默认版**，第一行标签必须是 `**English** | [简体中文](README.zh-CN.md)`。
- `README.zh-CN.md` 是**简体中文版**，第一行标签必须是 `[English](README.md) | **简体中文**`。
- 任何功能、用法、快捷键、配置、目录结构变化，**两份 README 都要同步更新**。
- `Project/README.md` 只是指向根目录 README 的占位文件，不要把文档写回那里。
- 详细中文说明也可参考 `C:\Users\admin\Desktop\tkF\.workbuddy\memory\*.md` 的历史工作日志（本地私有，不提交）。

## 许可规则（不要改动）

- 许可：**Attribution-NonCommercial License 1.0 (ANCL-1.0)** — 禁止商用；转载必须署名 `nailao946` 并附仓库链接；二次开发必须注明来源并保持相同许可。见 `LICENSE`（英文，准据）/ `LICENSE.zh-CN.md`。
- 不要删除或替换 LICENSE 文件；新增第三方素材/数据时在 README「Credits / 致谢」和 `LICENSE` 第 3 条范围内注明来源，并确认其允许非商业使用。