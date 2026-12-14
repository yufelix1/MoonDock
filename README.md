# MoonDock

基于 [Wolf](https://github.com/games-on-whales/wolf) 与 [Pegasus Frontend](https://github.com/mmatyas/pegasus-frontend) 的 Linux x86-64 双容器云游戏与复古模拟串流方案，通过 Moonlight 客户端在多终端低延迟游玩主机与 PC 游戏。

## 功能概览

- **多平台主机**：FC / SFC / GBC / GBA / NDS / PS1 / PSP / PS2 / 3DS / Wii（RetroArch）与 Switch（Eden）。
- **PC 游戏**：支持 Steam、Lutris 与 Windows 本地游戏（独立 Wine 前缀、多语言转区、CJK 字体与 DLL 覆盖、Gamescope 缩放）。
- **只读与存档隔离**：ROM 与原始封面只读挂载，所有模拟器存档、Steam 数据与 Wine 前缀集中存放于独立 `saves` 目录。

## 环境要求

- Linux x86-64 宿主机（支持飞牛 NAS / fnOS 及常见 Linux 发行版）
- Docker 与 Docker Compose
- `/dev/dri`（硬件编码/渲染）与 `/dev/uinput`（虚拟手柄）

## 快速开始

```bash
cp .env.example .env
# 编辑 .env，设置 UID/GID、Wolf 配置目录及 5 个互不嵌套的数据目录绝对路径

docker pull yufelix1/moondock-runtime:latest
docker compose up -d
```

1. 启动后，在 Moonlight 客户端搜索 `MoonDock`，通过 Wolf 日志中的配对码完成配对即可进入大厅。
2. 游戏中长按手柄 **`Start + Select`**（或 **`R3 + Select`**）约 2 秒即可退出当前游戏并返回大厅。

## 目录说明

- **主机 ROM**：放入 `roms/<平台>/`（如 `FC`、`GBA`、`NDS`、`PS1`、`PSP`、`PS2`、`3DS`、`Wii`、`Switch`）
- **Windows 本地游戏**：放入 `library/Windows/<游戏名>/`（需转区/特殊配置的作品也可放 `library/Galgame/<游戏名>/`）
- **封面与简介**：放入 `covers/<平台>/`（可选，未提供时自动排版生成默认封面）
- **BIOS 与密钥**：PS2 BIOS 放 `library/BIOS/pcsx2/bios/`（无 BIOS 时自动回退免 BIOS 核心）；Switch `prod.keys` 放 `library/BIOS/Switch/keys/`

## 文档与许可

- 进阶配置指南（Wine 参数与 NDS / PS1 说明）：[docs/CONFIG.md](docs/CONFIG.md)
- 第三方组件来源与许可清单：[docs/THIRD_PARTY.md](docs/THIRD_PARTY.md)
- 本仓库整合代码基于 [MIT License](LICENSE) 开源，不包含任何游戏 ROM、BIOS 或设备密钥文件。
