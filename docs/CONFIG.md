# 进阶配置指南（Wine 与主机平台）

本文档介绍 MoonDock 的 Windows / Wine 进阶参数配置（转区、DLL 覆盖、CJK 字体、缩放）及 NDS / PS1 平台使用说明。

## 一、Windows / Wine 进阶配置

对于需要日/中文转区、汉化补丁 DLL 注入、老式视频解码或低分辨率缩放的 Windows 游戏，可在游戏目录内放置 `gal.json`，或在 `library/Emulators/Profiles/Galgame/` 下放置全局 `默认.json` 或 `<游戏目录名>.json`。合并顺序为 `默认.json` → `<游戏目录名>.json` → 游戏目录内 `gal.json`（后者覆盖前者，`env` 字段按键合并）。`默认.json` 只对 `/library/Galgame/` 生效，`<游戏目录名>.json` 与 `gal.json` 对两个目录都生效。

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

- `title`：大厅中显示的名称；省略时依次使用 `covers/<Windows|Galgame>/<游戏目录名>.title.txt`、游戏目录内 `<游戏目录名>.title.txt`、目录名。
- `description`：简介文字（未提供 `.txt` 简介文件时使用）。
- `exe`：相对游戏目录的入口文件（`.exe` / `.bat` / `.cmd`）；省略时可在游戏目录放 `launch.txt`（内容为相对路径），再否则自动识别唯一可执行文件（Galgame 目录会忽略 `setup`、`uninstall`、`config` 等辅助程序）。
- `args`：传给游戏的额外参数数组，如 `["-windowed"]`。
- `arch`：新建 Wine 前缀的架构，`win32` 或 `win64`（只在前缀首次创建时生效）。
- `env`：额外环境变量对象，如 `{"DXVK_HUD": "0"}`。
- `locale`：语言区域，支持 `ja`、`zh_CN`、`zh_TW`、`en` 或完整 glibc locale 名称。
- `auto_dll_overrides`：是否为同目录常见钩子 DLL（`winmm`、`version`、`d3d9`、`ddraw`、`ole32`、`usp10`、`dinput8` 等）自动设置 `n,b`。
- `dll_overrides`：额外指定的 DLL 覆盖，支持数组 `["d3d9"]`、对象 `{"d3d9": "n,b"}` 或原始 `WINEDLLOVERRIDES` 字符串。
- `font_substitutes`：是否向该游戏独立 `WINEPREFIX` 自动注入 Noto CJK 字体链接与注册表字体替换。
- `gamescope`：全屏缩放，支持 `false`（默认）、`true`、`"1280x720"` 或 `{"width": 1280, "height": 720, "scaler": "fit"}`。
- `virtual_desktop`：若游戏与 `gamescope` 不兼容，可设为 `"1280x720"` 启用 Wine 虚拟桌面。
- `prefix`：可选，自定义 `/library/Wine/<name>` 前缀目录名（仅限字母、数字、`.`、`_`、`-`，最长 64 字符；用于多部作品共享存档）。

> ⚠️ 未设置 `prefix` 时，Wine 前缀目录名由游戏目录路径计算得出。**重命名或移动游戏目录会创建新的空前缀**，游戏内存档与设置看起来会"消失"（旧前缀仍保留在 `saves/Wine/` 中）。需要改名的作品请先设置固定的 `prefix`。

---

## 二、Switch（Eden）按键与画质配置

在 `library/Emulators/Profiles/Switch/` 下放置全局 `默认.json` 或 `<ROM 文件名（不含扩展名）>.json`，后者覆盖前者：

```json
{
  "buttons": { "a": "b", "b": "a" },
  "graphics": { "resolution": "2x", "aa": "fxaa" }
}
```

- `buttons`：把左侧 Switch 按键改为右侧按键原本的绑定。可用按键：`a b x y plus minus l r zl zr lstick rstick dup ddown dleft dright home`。
- `graphics.resolution`：`1x`、`1.25x`、`1.5x`、`2x`、`3x`。
- `graphics.aa`：`off`、`fxaa`、`smaa`。

## 三、封面、标题与简介

主机 ROM 与 PC 游戏都可以在 `covers/<平台>/` 下放置与 ROM 文件名（或 PC 游戏目录名）同名的附加文件，ROM 也可以直接放在 ROM 旁边：

- `<名称>.png` / `.jpg` / `.jpeg` / `.webp`：封面（自动排版为 2:3 海报）
- `<名称>.title.txt`：显示标题
- `<名称>.txt`：简介
- `<名称>.webm` / `.mp4`：预览视频

Steam 游戏使用 AppID 作为名称，例如 `covers/Steam/730.png`。

## 四、NDS 与 PS1 平台说明

- **NDS**：将 `.nds` / `.dsi` 放入 `roms/NDS/`；默认使用预装 `desmume2015_libretro.so` 并启用横屏左右分屏（`left/right`）。
- **PS1**：将 `.chd` / `.cue` / `.pbp` / `.m3u` / `.iso` 放入 `roms/PS1/`；多盘游戏推荐创建 `.m3u` 列表文件，大厅会自动合并为单个条目。默认使用预装 `pcsx_rearmed_libretro.so`。
- **核心升级**：若在 `/opt/moondock-emulators/cores/` 放入 `melonds_libretro.so` 或 `swanstation_libretro.so`，启动器会自动优先选用。
