<div align="center">

# 🗺️ Tarkov Interactive Map & Overlay

**English** | [简体中文](README.zh-CN.md)

A fully local Windows desktop app for **Escape from Tarkov** — offline interactive map, real-time **"where am I" tracker**,
**boss spawn monitor** and a **true-transparent always-on-top minimap overlay**.
It reads only the screenshots and log files the game writes to disk — no memory reading, no injection.

[![License](https://img.shields.io/badge/License-ANCL--1.0%20(Non--Commercial)%20%2B%20Attribution-red?style=flat-square)](LICENSE)
[![Download](https://img.shields.io/github/v/release/nailao946/tarkov-interactive-map-overlay?label=download%20exe&sort=semver&style=flat-square)](https://github.com/nailao946/tarkov-interactive-map-overlay/releases/latest)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?style=flat-square&logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/dependencies-Pillow%20only-green?style=flat-square)

**⬇️ [Download TarkovMap.exe](https://github.com/nailao946/tarkov-interactive-map-overlay/releases/latest)** &nbsp;·&nbsp; 📄 [License](LICENSE) &nbsp;·&nbsp; 📁 [Source](Project/)

</div>

![Tarkov Interactive Map & Overlay preview](Project/preview.png)

> **Note:** the in-app UI is currently in Chinese. Map names, data and code are language-independent; issues in English are welcome.

---

## ✨ Highlights

- 🗺️ **13 maps with multi-floor vector maps** — Ground Zero, Factory, Customs, Woods, Lighthouse, Shoreline, Interchange, Reserve, Streets of Tarkov, The Lab, Icebreaker, Labyrinth, Terminal. Infinite zoom, crisp SVG.
- 📍 **Real-time player position** — reads the coordinates & quaternion embedded in the game's own screenshot filenames, draws your position and facing direction on the map.
- 🪟 **Pixel-perfect transparent minimap** — a Win32 layered window that is transparent outside the map, click-through, always on top, never steals focus, circle or square, draggable after unlock.
- 👑 **Boss spawn tracker** — tells you whether bosses (Reshala, Killa, Tagilla, Shturman, Glukhar, Sanitar, Knight, Zryachiy, Kaban, Kollontay, Partisan, Cultist Priest, The Wedge, Black Division, …) have spawned in **this raid**, how many are alive, and marks their spawn positions on the map.
- ✅ **Quest / loot / key helper** — quest "go to" markers with per-objective pins, container & loose-loot spawn points, fuzzy key search across all maps.
- 🔄 **Automatic map & floor switching** — watches the game log for map changes and derives the current floor from your height and position.
- ⌨️ **Fully customizable** — key bindings, minimap corner/size/shape/offset, per-map filter memory.

---

## 🧩 Features

### 🗺️ Interactive map

- 13 maps, multi-floor (floor tabs or **Alt + mouse wheel** to switch floors), vector SVG maps rendered with any-DPI clarity.
- **Auto floor switching**: after locating, the map jumps to the floor you are on. Clicking another floor is a temporary look; once the player changes floor it follows again. A hint under the floor tabs shows the detection result and reason (e.g. `2F (height 26.3)`).
- Marker categories with icons and counts: extracts (PMC / Scav / transfer), spawns (PMC / Scav / sniper), keys, fixed weapons, quest & story locations, keycard doors/files, bosses.
- **Per-map filters**: by default only PMC extracts, transfer points and snipers are ticked; your filter selection is remembered per map.
- Click an extract or key to see its description and guide screenshots (click an image to zoom in full screen).
- Sniper Scavs are shown on **every floor** (amber dashed ring) on both the main map and the minimap.

### 👑 Boss spawn monitor

- Reads boss-related events from the game's own log (`|aiData|` trace lines). **Does not read memory or inject into the game.**
- **Top status strip**: compact badges such as `● Reshala 2 · ● Knight planned · ● PMC 4`.
  - 🟢 green = spawned (and still alive)
  - 🔴 red = planned to spawn, not yet confirmed
  - ⚪ grey = not spawned / already cleared
  - the number is the remaining alive count of that boss.
- **Minimap status row**: the same information compressed into one line above the minimap (`● Scav 13 · ● Knight · ● PMC 0`); overflow is truncated to `+N`.
- **AI PMC count**: `pmcUSEC` / `pmcBEAR` activation records are counted as `PMC N`.
- **Boss red dots on the map**: when a boss activates, its `pos:(x, y, z)` is converted to map pixel coordinates using the per-map calibration and drawn as a red dot + name on the same floor; disappears after you leave the raid. Click a dot to open that boss's detail popup.
- **Boss popup**: shows the raid state (`spawned` / `spawned & all killed` / `planned, not yet activated` / `not spawned this raid`), alive count, kill count, red-dot count, spawn areas and spawn chance; auto-refreshes every 2.5 s while open.
- Boss detection needs the game's `aiData` trace logging enabled. If it is off, the status strip shows a hint and offers **one-click enable**, which edits `Logging.config` (a backup is created; you can restore it at any time). Restart the game for it to take effect.
- Cultists are judged by the 22:00–07:00 time window: a daytime raid with not enough time left is reported as "not spawned".
- Not guaranteed: exact live boss positions (red dots show the activation position from the log, not live tracking), and PvP / online PvE sessions or maps that cannot run locally (e.g. Streets of Tarkov boss data).

### 🪟 Floating minimap overlay

- **True transparency** — a Win32 layered window with per-pixel alpha (`UpdateLayeredWindow` + Pillow): everything outside the map is fully transparent, so you can see the game underneath.
- Does **not** take focus (not in Alt+Tab), **always on top**, anchored to any screen corner (default top-right), square or circle.
- **Lock / unlock**: locked by default = mouse click-through. Press `Ctrl+Shift+L` (or use the checkbox in settings) to unlock: the window becomes clickable and shows an amber dashed border, so you can drag the minimap anywhere; the offset is saved on release. Press again to re-lock and become click-through.
- **Nudge position** in Settings → Floating map → position nudge (`↑←→↓` moves 8 px, hold `Shift` for 1 px, "reset" returns to the corner anchor). Works while locked, even inside the game.
- Position = corner anchor + pixel offset (`minimap_offset_x/y`), shared by dragging and the nudge buttons; survives restarts.
- **Follows the player**: centres on your position when located, position and heading are interpolated smoothly every frame (30 fps); falls back to a full-map overview when no position is available.
- Same markers as the main map: real icons with category-coloured rings, other floors reduced to small dots, icons auto-shrink on dense maps, sniper markers shown on every floor.
- Zoom / filter changes on the main map are pushed at ~30 Hz; the minimap updates within ~50 ms.
- The minimap basemap is re-rasterised from the vector source (longest side 2400 px) and cropped to the viewport **before** scaling, so it stays sharp even when the main map is zoomed to 8×.
- Player heading: a white-outlined notched arrow projected from the Unity quaternion onto each map's pixel axes; falls back to a green dot when the heading is invalid.

### ✅ Quests, loot & keys

- **Quest panel**: search, mark as completed, hide completed, mark as accepted, show a pin for each objective location (click to jump to the floor and zoom, pulses with a numbered orange pin; multiple selections and restart-safe via `localStorage`).
- **Loot spawn points**: containers and loose loot with Chinese search, tick to show on both the main map and the minimap, per-map memory. Containers use category glyphs; loose items use their real in-game icons.
- **Fuzzy key search**: one index across all 13 maps; clicking a result switches to the right map & floor, zooms to the door and plays a ripple.

### ⌨️ Global hotkeys

All hotkeys work while the game is running and are rebindable in Settings.

| Default | Action |
|---|---|
| `Ctrl + Shift + M` | Show / hide minimap |
| `Ctrl + Shift + L` | Lock / unlock minimap (unlocked = draggable + amber dashed border; locked = click-through) |
| `Ctrl + Shift + T` | Toggle auto-tracking |
| `Ctrl + Shift + ↑ / ↓` | Minimap zoom in / out |

Settings shows whether each hotkey was registered successfully and names the conflicting program if occupied; rebind and click "re-register" — no restart needed.
If the game runs **as administrator**, run this tool as administrator too, otherwise Windows blocks hotkey messages while the fullscreen game has focus.

---

## 🚀 Quick Start

### Option A — run the source (needs Python 3.10+ and Pillow)

```bat
pip install -r requirements.txt
cd Project
python app.py          # desktop window (uses the built-in Microsoft Edge app mode)
python app.py --web    # browser mode → http://127.0.0.1:8787
```

On Windows you can also double-click `Project\启动.bat` (Start.bat).

### Option B — prebuilt EXE

Download [`TarkovMap.exe`](https://github.com/nailao946/tarkov-interactive-map-overlay/releases/latest) from the Releases page (or build it yourself, see below) and double-click it.
It opens the main map in an Edge "app mode" window (no address bar, no tabs) and creates the click-through transparent minimap at the same time. Switch between the game and the map with `Alt + Tab`.

### 🏁 First run

1. Open **Settings** and check the screenshot folder and the game log folder (they are auto-detected; set them manually if your install is in a custom location).
2. Bind the screenshot key to the same key you use in game (default `F11` / `PrintScreen` configurable).
3. Click **Locate once** to verify the position, or **Track** to let the tool take a screenshot automatically after each raid starts and stop when you return to the lobby.
4. Press `Ctrl+Shift+L` to unlock the minimap, drag it where you like, press again to lock.

> `TARKOV_PORT` environment variable overrides the HTTP port (default `8787`).

---

## 📍 How the player tracking works

Screenshots taken by the game contain the player's coordinates and orientation in their filename:

```
YYYY-MM-DD_HH-MM-SS_X, Y, Z_QX, QY, QZ, QW_.png
```

For every map, a set of calibration parameters (the same convention as eftarkov.com) converts world coordinates into map pixel coordinates. The tool only reads **screenshot file names and log files** — no memory reading, no injection.

The tool simulates the configured screenshot key with `SendInput`, waits for the new screenshot, parses its filename, updates the position / floor / heading, and optionally deletes the screenshot afterwards (only files that match the game's screenshot naming pattern, never other images).

---

## 👑 How boss detection works

Relevant log events (`|aiData|`):

- `Init Boss wave:<role> ShallSpawn:<bool> BossChance:<n>` → planned / not planned
- `Bot activate role:<role> pos:(...)` → actually spawned (confirmed)
- `Group set boss.` → spawn area
- `bot dispose:` + `BotDied pos:` → killed

Map and raid boundaries come from `|application|` (`RaidId:..., Locations:...`), `GameStarted` and `client/match/local/end`.

So **"planned to spawn" does not mean it spawned** — only an activation record counts as "spawned".

---

## 🏢 Floor auto-switching & calibration

Floor resolution order: **player calibration → floor zone (XZ polygon + height) → floor sample points → nearest floor slab by height tolerance → height bands**.
The hint under the floor tabs shows the result, current height and the reason (height table / floor zone / sample / manual calibration).

If a map's default height bands are half a floor off:

1. Stand at that spot and click the **correct floor** in the floor panel.
2. Click **Calibrate** (top-right of the floor panel).

The tool remembers "this coordinate = this floor" in `floor_calib.json` next to the program, and:

- automatically converts up/down floors using the storey height (±3.2 m per floor), so you don't need to calibrate every floor;
- corrects the whole map's height table by deriving a global offset from the calibration point;
- persists across restarts and raids. To reset, delete `floor_calib.json` or call `POST /api/floor/calibrate/clear`.

Manual tuning is also possible: add `floorZones` (`minY`/`maxY`) or `floorBands` to `Project/data/locator_configs.json`, or set `floorStorey` per map (default 3.2 m).

---

## 📦 Build the EXE from source

```bat
pip install pillow pyinstaller
cd Project
python -m PyInstaller --noconfirm --clean TarkovMap.spec
copy dist\TarkovMap.exe ..\TarkovMap.exe
```

Or double-click `Project\build.bat`. The single-file EXE bundles `static/`, `data/` and `assets/`; no pywebview needed.

---

## 📁 Project structure

```
tarkov-interactive-map-overlay/
├─ Project/                     All source code, data and build scripts
│  ├─ app.py                    Backend: HTTP server, Edge window, log watcher, locator, hotkeys, process control
│  ├─ boss_monitor.py           Boss spawn parser (ported from tarkov-boss's LogReader)
│  ├─ minimap_overlay.py        True-transparent layered minimap (Win32 UpdateLayeredWindow + Pillow)
│  ├─ static/                   Front-end (index.html / app.js / style.css / floating.html)
│  ├─ data/                     Maps, calibration, log mappings, quests, bosses, loot points
│  ├─ assets/                   Vector maps (SVG), pre-rasterised basemaps, icons, boss portraits, loot icons
│  ├─ TarkovMap.spec            PyInstaller spec
│  ├─ build.bat                 One-click build (outputs to the parent folder)
│  └─ 启动.bat                  Run from source
├─ AItool/                      Debug / data-generation tools (not required at runtime)
├─ requirements.txt
├─ LICENSE
└─ README.md / README.zh-CN.md
```

Runtime files created next to the EXE: `config.json`, `floor_calib.json`, `imgcache/` (map/guide image cache, safe to delete — re-downloaded on demand).

---

## 🧪 Dev & data tools

| Script (`AItool/`) | Purpose |
|---|---|
| `test_boss_parity.py` | Regression test of the boss parser against real log samples from the tarkov-boss repo |
| `test_boss_points.py` / `check_boss_coords.py` | Verify boss / PMC coordinate → map pixel conversion with real raid logs |
| `snapshot_logs.py` | Truncate a real log to a point in time ("still in raid") for offline UI reproduction |
| `make_test_logs.py` | Generate fake raid logs (Customs / Factory / AI logging off) to test the state pipeline without the game |
| `preview_minimap.py` | Render the minimap to PNG for layout / colour / sharpness checks |
| `rasterize_maps.py` | Re-rasterise the SVG maps into minimap basemaps with headless Edge |
| `floor_bands_report.py` / `check_floor.py` | Check floor height bands against logs / test a single screenshot coordinate |
| `stress_minimap.py` / `watch_overlay.py` / `compare_old_minimap.py` | Real-window stress test: GDI/USER handles, memory, "not responding", frame time |
| `bench_boss.py` | Boss parser performance (first load / rebuild / incremental) |
| `build_loot_data.py` / `build_loot_icons.py` | Regenerate loot points / download loot icons (needs internet) |
| `extract.mjs` / `extract_boss.mjs` / `download.mjs` | Extract map / boss data and assets (Node.js) |

---

## 🛡️ Safety & game files

- The game folder and its `Logs` directory are opened **read-only** (files are read and closed immediately; the registry is only queried for the install path).
- Screenshots are parsed by **filename only**; the only write/delete operation is removing the matched screenshot files when you explicitly enable auto-delete (naming-pattern filter, skips files modified within the last 2 seconds).
- The tool writes only its own `config.json`, `floor_calib.json`, `imgcache/` — plus `Logging.config` **only** when you click "enable AI trace logging" (with automatic backup and one-click restore).
- No memory reading, no DLL injection, no game file modification.

---

## 🛠️ Tech Stack

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Pillow](https://img.shields.io/badge/Pillow-3776AB?style=flat-square&logo=python&logoColor=white)
![Win32](https://img.shields.io/badge/Win32-Layered%20Window-0078D6?style=flat-square&logo=windows&logoColor=white)
![JavaScript](https://img.shields.io/badge/Front--end-Vanilla%20JS-F7DF1E?style=flat-square&logo=javascript&logoColor=black)
![SVG](https://img.shields.io/badge/Maps-SVG-FFB13B?style=flat-square&logo=svg&logoColor=white)

---

## 📄 License

This project is **source-available for non-commercial use** under the
**Attribution-NonCommercial License 1.0 (ANCL-1.0)** — see [LICENSE](LICENSE) (English) and [LICENSE.zh-CN.md](LICENSE.zh-CN.md) (中文).

You are free to use, modify and share it for **non-commercial** purposes, provided that:

- ✅ **Credit the source** — any repost / redistribution must credit **nailao946** and link back to this repository;
- ✅ **Derivatives must credit the source** — clearly state "based on Tarkov Interactive Map & Overlay by nailao946", note your changes, and keep the same license;
- ❌ **No commercial use** — selling, paid distribution, ad-supported products, client work, paid services, etc. require prior written permission from the author.

---

## 🙏 Credits

- Map, boss, quest and marker data: [eftarkov.com](https://www.eftarkov.com) (Escape from Tarkov Chinese Wiki)
- Loot spawn points: [tarkov-helper.cn](https://tarkov-helper.cn/maps)
- Boss log parsing logic ported from [tarkov-boss](https://github.com/seongjin-lab/tarkov-boss) (MIT)
- Escape from Tarkov is a trademark of Battlestate Games; this is an unofficial fan-made tool, not affiliated with or endorsed by Battlestate Games.

Third-party data and images remain subject to their own terms; see [LICENSE](LICENSE) section 3.

---

⭐️ From [nailao946](https://github.com/nailao946)