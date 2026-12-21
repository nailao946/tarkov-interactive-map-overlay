<div align="center">

# 🗺️ Tarkov Interactive Map & Overlay（塔科夫本地互动地图 + 悬浮小地图）

[English](README.md) | **简体中文**

本地复刻 eftarkov.com 的互动地图 + **本局首领（BOSS）刷新状态** + 真透明悬浮小地图的全功能 **Windows 桌面应用**，
可打包成单文件 exe，双击即用。只读取游戏自己写盘的截图文件名与日志，**不读内存、不注入**。

[![License](https://img.shields.io/badge/License-ANCL--1.0%20(非商用%20%2B%20署名)-red?style=flat-square)](LICENSE.zh-CN.md)
[![Download](https://img.shields.io/github/v/release/nailao946/tarkov-interactive-map-overlay?label=download%20exe&sort=semver&style=flat-square)](https://github.com/nailao946/tarkov-interactive-map-overlay/releases/latest)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?style=flat-square&logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/dependencies-Pillow%20only-green?style=flat-square)

**⬇️ [下载 TarkovMap.exe](https://github.com/nailao946/tarkov-interactive-map-overlay/releases/latest)** &nbsp;·&nbsp; 📄 [许可协议](LICENSE.zh-CN.md) &nbsp;·&nbsp; 📁 [源码](Project/)

</div>

![预览](Project/preview.png)

> 应用界面目前为中文；英文版说明见 [README.md](README.md)，欢迎用中/英文提 issue。

---

## ✨ 亮点

- 🗺️ **13 张多楼层矢量地图**：中心区、工厂、海关、森林、灯塔、海岸线、立交桥、储备站、塔科夫街区、实验室、破冰船、迷宫、码头，SVG 任意放大都清晰。
- 📍 **实时定位**：解析游戏截图文件名里的坐标与四元数，在地图上画出你的位置与精确朝向。
- 🪟 **逐像素透明悬浮小地图**：Win32 分层窗口，地图之外完全透明，鼠标穿透、始终置顶、不抢焦点；方形/圆形可切换，解锁后可拖动。
- 👑 **首领刷新监测**：读取游戏日志判断本局首领是否刷新、剩余存活数量，并在地图上标出刷新位置。
- ✅ **任务 / 物资 / 钥匙**：任务目标逐个标点并自动切层、容器与散落物资刷新点、13 张图统一钥匙模糊搜索。
- 🔄 **自动切图、自动换层**：日志切图、按高度与区域判定楼层，支持一次校准修整张图。

---

## 🧩 功能

### 🗺️ 地图

- 13 张地图、多楼层（页签或 **Alt+滚轮** 切层），地图为矢量 SVG，任意放大都清晰
- **自动换层**：定位后自动切到玩家所在楼层；手动点其它层只是“临时查看”，玩家上下楼后自动恢复跟随
- 楼层面板下方实时显示识别结果（例如「识别到 2 层（高度 26.3）」）
- 标记点/撤离点/出生点/钥匙/固定武器/任务/剧情/文件，左侧筛选带图标 + 全选/分类全选
- 筛选默认只勾选「撤离点 - PMC」「撤离点 - 转移点」和狙击手，其余默认关闭；每张图的筛选、物资、楼层选择都会被记住
- 点击撤离点/钥匙 → 说明 + 攻略截图，点图全屏放大
- **狙击手一律不分楼层**：在任何一层都用琥珀色虚线环标出（主地图与小地图一致）

### 👑 首领刷新状态（本局刷没刷）

- 读取游戏日志里的首领刷新记录，判断**本局是否刷新**、是否已被击杀，不读内存、不注入
- **顶部状态条**：主界面顶部一行小徽标（`● Reshala 2 · ● Knight 计划 · ● PMC 4`），**绿=已刷新（还有活着的）、红=计划刷新、灰=未刷新/已清掉**；数字是该首领**剩余存活数量**
- **小地图顶部一行**：同样信息压成极简版（`● 游荡者 13 · ● Knight · ● PMC 0`），一行放不下时自动截断成 `+N`
- **AI PMC 数量**：日志里的 `pmcUSEC` / `pmcBEAR` 激活记录会统计成 `PMC N`（蓝点），没有记录时显示灰色的 `PMC 0`
- **地图红点**：首领刷新后，把日志里的 `pos:(x, y, z)` 按每张图的标定参数换算成地图像素坐标，用**红点 + 名字**标出刷新位置；同层才显示，撤离后自动消失，点红点可直接打开该首领详情
- **点击地图上的 BOSS 图标**：弹窗最上方直接给出「本局状态：已刷新 / 已刷新·已全部击杀 / 计划刷新，尚未检测到激活 / 本局未刷新」，并附带存活数、击杀数、图上红点数、刷新区域、刷新率；弹窗打开期间每 2.5 秒自动刷新
- 需要游戏开着 `aiData` 的 Trace 日志：顶部状态条会提示「未开启 AI 详细日志」，点 **一键开启** 会自动改 `Logging.config` 并**备份原文件**，重启游戏后生效；也可以随时恢复原设置
- 支持的首领：Killa、Tagilla、Reshala、Shturman、Glukhar、Sanitar、Knight（含 Big Pipe / Birdeye）、Zryachiy、Kaban、Kollontay、Partisan、邪教祭司、The Wedge、黑色军团，以及游荡者 / 掠夺者 / 感染塔吉拉等特殊 AI
- 邪教徒按 22:00–07:00 的时间窗判断，白天开局且剩余时间不够时直接判为“未刷新”

### 🪟 悬浮地图（真 Overlay）

- **真正的透明**：Win32 分层窗口逐像素 alpha 渲染，地图之外完全透明，能看穿下方的游戏
- **不抢焦点**（不在 Alt+Tab 里）、**始终置顶**、四角锚定（默认右上角），方形/圆形可切换
- **锁定 / 解锁**：默认锁定 → 鼠标穿透，不挡游戏点击；按 `Ctrl+Shift+L`（或设置里的复选框）解锁后，
  窗口转成可命中并出现一圈**琥珀色虚线框**，此时可以直接用鼠标把小地图拖到任意位置，松手自动记住偏移；再按一次锁定，恢复穿透
- **位置微调**：设置 → 悬浮地图 → 「位置微调」里用 ↑←→↓ 每次挪 8px，**按住 Shift 点箭头 = 1px**，「复位」回到四角原点；微调不要求解锁，游戏里也能用
- 位置 = 角点 + 像素偏移（`minimap_offset_x/y`），拖动和 XY 按钮写的是同一个值，重启程序不会丢
- 玩家跟随：有定位时以玩家为中心，位置/朝向按帧插值平滑移动（30fps）；无定位时自动全览
- 标记使用真实图标 + 分类色环，其他楼层缩为小色点，密集地图自动缩小图标
- 大地图缩放/筛选变化约 30Hz 推送，小地图 50ms 内可见更新
- 小地图底图按矢量源重新栅格化（最长边 2400px），且**先按视口裁切再缩放**，主地图放大到 8 倍时小地图仍接近 1:1
- 玩家用白边凹尾箭头显示精确朝向（四元数投影到各地图像素轴），无有效朝向时退回绿色圆点

### ✅ 任务 / 物资 / 钥匙

- 任务面板：搜索、标记完成、隐藏已完成、标记已接取、按目标位置逐个标点并自动切层
- 物资刷新点：容器 / 散落物资，中文搜索、勾选显示，主地图与小地图同步，选择按地图记忆；容器用类别图标，散落物资用真实物品图标
- 钥匙模糊搜索：13 张图统一索引，点击结果自动切图、切层、居中放大并播放波纹

### ⌨️ 全局快捷键

游戏运行时也生效，设置里可改。

| 默认 | 功能 |
|---|---|
| Ctrl+Shift+M | 开关悬浮地图 |
| Ctrl+Shift+L | 锁定/解锁（解锁=可鼠标拖动 + 琥珀虚线框；锁定=鼠标穿透） |
| Ctrl+Shift+T | 开关自动截图追踪 |
| Ctrl+Shift+↑ / ↓ | 悬浮地图放大/缩小 |

> 设置页「全局快捷键」下方会实时显示**每个热键是否注册成功**；被别的程序占用会直接点名，
> 改个组合或关掉占用程序后点「↻ 重新注册」即可，不用重启程序。
> 若游戏以**管理员身份**运行，本程序也要用管理员启动，否则系统会把热键消息挡在全屏游戏之外。

---

## 🚀 快速开始

### 方式一：源码运行（需要 Python 3.10+ 与 Pillow）

```bat
pip install -r requirements.txt
cd Project
python app.py          # 桌面窗口（系统 Edge 应用模式）
python app.py --web    # 浏览器模式 → http://127.0.0.1:8787
```

也可以直接双击 `Project\启动.bat`。

### 方式二：下载 / 打包 exe

从 [Releases](https://github.com/nailao946/tarkov-interactive-map-overlay/releases/latest) 下载 `TarkovMap.exe`（或按下文自行打包），双击即可。
exe 打开后会用系统 Edge 的「应用模式」窗口显示主地图（无地址栏、无标签页），同时创建一张**逐像素透明、鼠标穿透、始终置顶**的悬浮小地图。游戏和地图之间 `Alt+Tab` 切换。

### 🏁 首次使用

1. 设置里确认截图目录、日志目录（默认自动探测，装在自定义目录时手动指定）
2. 绑定与游戏内一致的截图按键（默认 F11 / PrintScreen 可改）
3. 「定位一次」验证位置，或「追踪」：只在日志检测到进入战局时自动截图，回大厅自动暂停
4. 按 `Ctrl+Shift+L` 解锁小地图拖动位置，再按一次锁定恢复穿透

> 环境变量 `TARKOV_PORT` 可覆盖 HTTP 端口（默认 `8787`）。

---

## 📍 定位原理

塔科夫游戏内截图文件名自带坐标与朝向：

```
YYYY-MM-DD_HH-MM-SS_X, Y, Z_QX, QY, QZ, QW_.png
```

每张地图一组校准参数（与 eftarkov.com 一致）做世界坐标→地图像素转换。只读截图文件名与日志，**不读内存、不注入**。
程序用 `SendInput` 模拟截图按键，等待新截图出现，解析文件名后更新位置/楼层/朝向；可选在定位后删除截图（只匹配游戏截图命名，不会误删其他图片）。

---

## 👑 首领刷新原理

日志里的事件链（`|aiData|`）：

- `Init Boss wave:<role> ShallSpawn:<bool> BossChance:<n>` → 计划 / 不计划
- `Bot activate role:<role> pos:(...)` → 实际激活（确认已刷）
- `Group set boss.` → 刷新区域
- `bot dispose:` + `BotDied pos:` → 击杀

地图来自 `|application|` 的 `RaidId:..., Locations:...`，战局起止来自 `GameStarted` / `client/match/local/end`。

因此：**计划刷新 ≠ 一定刷出来**，只有检测到激活记录才算“已刷新”。
不保证首领当前位置：红点画的是**日志里的刷新位置**（`Bot activate` 那一刻的坐标），首领跑远后红点仍停在出生点，可以当成“这片区域有这个首领”的提示。
不支持：PvP、在线 PvE、以及无法本地运行的地图（如塔科夫街区）的首领监测。

---

## 🏢 楼层自动换层与校准

楼层判定顺序：**玩家标定 → 区域（XZ 多边形 + 高度）→ 楼层采样点 → 楼板区域就近归层 → 高度分带**。
楼层面板下方会显示识别结果、当前高度和**判定依据**（`高度表 / 楼层区域 / 采样点 / 手动标定 …`）。

### 🎯 楼层不准怎么办：一次「校准」修整张图

1. 站在那个位置，在楼层面板点一下**正确的那一层**
2. 点面板右上角的 **校准**

程序会把「这个坐标 = 这一层」记到程序目录的 `floor_calib.json`，并且：

- **同一栋楼按层高自动换算**：标定后上下楼（±3.2m/层）都能正确识别，不需要每层都标
- **整张图的高度表一起校正**：用标定点反推高度分带的整体偏差（`offset`），其它建筑也跟着修正
- 标定持久化，重启、换战局都有效；想重来就删掉 `floor_calib.json`（或调 `POST /api/floor/calibrate/clear`）

想手工调数据：`Project/data/locator_configs.json` 里补 `floorZones`（区域加 `minY`/`maxY`）、`floorBands`，或给单个地图加 `floorStorey`（层高，默认 3.2m）。

---

## 📦 打包 exe

```bat
pip install pillow pyinstaller
cd Project
python -m PyInstaller --noconfirm --clean TarkovMap.spec
copy dist\TarkovMap.exe ..\TarkovMap.exe
```

或双击 `Project\build.bat`。产物为单个 `TarkovMap.exe`，内置 `static/`、`data/`、`assets/`，无 pywebview 依赖。

---

## 📁 目录结构

```
tarkov-interactive-map-overlay/
├─ Project/                     全部工程文件（源码 + 资源 + 打包脚本）
│  ├─ app.py                    后端：HTTP 服务、窗口、日志监听、定位、热键、进程管理
│  ├─ boss_monitor.py           首领刷新解析（移植自开源项目 tarkov-boss 的 LogReader）
│  ├─ minimap_overlay.py        真透明分层小地图（Win32 UpdateLayeredWindow + PIL）
│  ├─ static/                   前端界面（index.html / app.js / style.css / floating.html）
│  ├─ data/                     地图、校准、日志映射、任务、首领、物资点位
│  ├─ assets/                   地图 SVG、透明底图、图标、首领头像、物资图标
│  ├─ TarkovMap.spec            PyInstaller 打包配置
│  ├─ build.bat                 一键打包（产物输出到上一层）
│  └─ 启动.bat                  源码运行
├─ AItool/                      调试 / 数据生成工具（不影响运行，可单独使用）
├─ requirements.txt
├─ LICENSE / LICENSE.zh-CN.md
└─ README.md / README.zh-CN.md
```

运行时会在程序目录生成：`config.json`、`floor_calib.json`、`imgcache/`（官网图片缓存，可删，会自动重新下载）。

---

## 🧪 AItool 调试工具

| 脚本（`AItool/`） | 作用 |
|---|---|
| `test_boss_parity.py` | 用 tarkov-boss 仓库的真实日志样本逐字段校验首领解析（回归测试） |
| `test_boss_points.py` / `check_boss_coords.py` | 用真实日志验算首领/PMC 坐标 → 地图像素坐标，检查落点是否越界 |
| `snapshot_logs.py` | 把真实日志截断到某一时刻，做成「还在战局中」的快照，离线复现界面 |
| `make_test_logs.py` | 生成假的战局日志（海关/工厂/未开 AI 日志），没有游戏也能验证状态链路 |
| `preview_minimap.py` | 把小地图渲染成 PNG，检查状态条排版与配色、清晰度 |
| `rasterize_maps.py` | 用 Edge 无头模式把矢量地图重新栅格化成小地图底图 |
| `floor_bands_report.py` / `check_floor.py` | 核对楼层高度表 / 用一张截图的坐标验算楼层判定 |
| `stress_minimap.py` / `watch_overlay.py` / `compare_old_minimap.py` | 真窗口压测：句柄、内存、是否“未响应”、单帧耗时 |
| `bench_boss.py` | 首领解析性能（首次载入 / 单次重建 / 增量） |
| `build_loot_data.py` / `build_loot_icons.py` | 重新生成物资点位 / 下载物资图标（需联网） |
| `extract.mjs` / `extract_boss.mjs` / `download.mjs` | 从 eftarkov.com 提取地图/首领数据、下载资源（Node.js） |

---

## 🛡️ 稳定性与游戏文件安全

- 游戏目录与 `Logs` **全程只读**（文件读完即关，注册表只查询安装路径）
- 截图只按文件名解析坐标，不打开图片；开启自动删除时只删除匹配游戏截图命名的文件，并跳过 2 秒内刚修改的文件
- 程序只写自己的 `config.json`、`floor_calib.json`、`imgcache/`；只有当你主动点击「一键开启 AI 详细日志」时才会修改 `Logging.config`（自动备份，可一键还原）
- 分层窗口渲染循环泵消息、GDI 资源复用、地图位图/图标 LRU 缓存、HTTP/1.1 长连接、截图与日志目录变更检测，长时间挂机不泄漏、不卡死

---

## 🛠️ 技术栈

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Pillow](https://img.shields.io/badge/Pillow-3776AB?style=flat-square&logo=python&logoColor=white)
![Win32](https://img.shields.io/badge/Win32-Layered%20Window-0078D6?style=flat-square&logo=windows&logoColor=white)
![JavaScript](https://img.shields.io/badge/Front--end-Vanilla%20JS-F7DF1E?style=flat-square&logo=javascript&logoColor=black)
![SVG](https://img.shields.io/badge/Maps-SVG-FFB13B?style=flat-square&logo=svg&logoColor=white)

---

## 📄 开源许可

本项目采用 **署名-非商业性使用许可 1.0（ANCL-1.0）**，详见 [LICENSE.zh-CN.md](LICENSE.zh-CN.md)（中文）与 [LICENSE](LICENSE)（英文，冲突时以英文为准）：

- ✅ **允许**：非商业目的的免费使用、修改、分享
- ✅ **转载必须注明出处**：需署名原作者 **nailao946** 并附上本仓库链接
- ✅ **二次开发必须注明来源**：说明「基于 nailao946 的 Tarkov Interactive Map & Overlay 二次开发」及修改内容，并以相同许可发布、公开源代码
- ❌ **禁止商用**：出售、付费分发、带广告/赞助的产品或服务、外包项目等，均需事先取得作者书面许可

---

## 🙏 致谢

- 地图 / 首领 / 任务数据来自 [eftarkov.com](https://www.eftarkov.com)（逃离塔科夫中文 Wiki）
- 物资点位来自 [tarkov-helper.cn](https://tarkov-helper.cn/maps)
- 首领判定逻辑移植自 [tarkov-boss](https://github.com/seongjin-lab/tarkov-boss)（MIT）
- Escape from Tarkov 是 Battlestate Games 的商标；本项目为爱好者制作的第三方工具，与官方无关

第三方数据与图片仍受其各自条款约束，见 [LICENSE](LICENSE) 第 3 条。

---

⭐️ From [nailao946](https://github.com/nailao946)