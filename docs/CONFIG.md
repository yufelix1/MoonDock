# 进阶配置指南（Wine 与主机平台）

本文档介绍 MoonDock 的 Windows / Wine 进阶参数配置（转区、DLL 覆盖、CJK 字体、缩放）及 NDS / PS1 平台使用说明。

## 一、Windows / Wine 进阶配置

对于需要日/中文转区、汉化补丁 DLL 注入、老式视频解码或低分辨率缩放的 Windows 游戏，可在游戏目录内放置 `gal.json`，或在 `library/Emulators/Profiles/Galgame/` 下放置全局 `默认.json` 或 `<游戏目录名>.json`（游戏目录内 `gal.json` 优先级最高）。

> `/library/Galgame/` 目录默认开启日语转区、常见钩子 DLL 自动覆盖与 CJK 字体映射；`/library/Windows/` 目录默认保持原样，放入 `gal.json` 后同样生效。

### 配置示例

```json
{
  "title": "自定义显示名称",
  "exe": "Game.exe",
  "locale": "ja",
  "dll_overrides": ["version", "winmm"],
  "gamescope": "1280x720",
  "env": {
    "DXVK_HUD": "0"
  }
}
```

### 字段说明

- `exe`：相对游戏目录的入口文件（`.exe` / `.bat` / `.cmd`）；省略时自动识别唯一可执行文件。
- `locale`：语言区域，支持 `ja`、`zh_CN`、`zh_TW`、`en` 或完整 glibc locale 名称。
- `auto_dll_overrides`：是否为同目录常见钩子 DLL（`winmm`、`version`、`d3d9`、`ddraw`、`ole32`、`usp10`、`dinput8` 等）自动设置 `n,b`。
- `dll_overrides`：额外指定的 DLL 覆盖，支持数组 `["d3d9"]`、对象 `{"d3d9": "n,b"}` 或原始 `WINEDLLOVERRIDES` 字符串。
- `font_substitutes`：是否向该游戏独立 `WINEPREFIX` 自动注入 Noto CJK 字体链接与注册表字体替换。
- `gamescope`：全屏缩放，支持 `false`（默认）、`true`、`"1280x720"` 或 `{"width": 1280, "height": 720, "scaler": "fit"}`。
- `virtual_desktop`：若游戏与 `gamescope` 不兼容，可设为 `"1280x720"` 启用 Wine 虚拟桌面。
- `prefix`：可选，自定义 `/library/Wine/<name>` 前缀目录名（用于多部作品共享存档）。

---

## 二、NDS 与 PS1 平台说明

- **NDS**：将 `.nds` / `.dsi` 放入 `roms/NDS/`；默认使用预装 `desmume2015_libretro.so` 并启用横屏左右分屏（`left/right`）。
- **PS1**：将 `.chd` / `.cue` / `.pbp` / `.m3u` / `.iso` 放入 `roms/PS1/`；多盘游戏推荐创建 `.m3u` 列表文件，大厅会自动合并为单个条目。默认使用预装 `pcsx_rearmed_libretro.so`。
- **核心升级**：若在 `/opt/moondock-emulators/cores/` 放入 `melonds_libretro.so` 或 `swanstation_libretro.so`，启动器会自动优先选用。
