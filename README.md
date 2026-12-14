# MoonDock

基于 [Wolf](https://github.com/games-on-whales/wolf) 与 [Pegasus Frontend](https://github.com/mmatyas/pegasus-frontend) 的 Linux x86-64 双容器云游戏与复古模拟串流方案，通过 Moonlight 客户端在多终端低延迟游玩主机与 PC 游戏。

## 功能概览

- **多平台主机**：FC / SFC / GBC / GBA / NDS / PS1 / PSP / PS2 / 3DS / Wii（RetroArch）与 Switch（Eden）。
- **PC 游戏**：支持 Steam、Lutris 与 Windows 本地游戏（独立 Wine 前缀、多语言转区、CJK 字体与 DLL 覆盖、Gamescope 缩放）。
- **只读与存档隔离**：ROM 与原始封面只读挂载，所有模拟器存档、Steam 数据与 Wine 前缀集中存放于独立 `saves` 目录。

## 快速开始

```bash
cp .env.example .env
docker pull yufelix1/moondock-runtime:latest
docker compose up -d
```

1. 启动后，在 Moonlight 客户端搜索 `MoonDock`，通过 Wolf 日志中的配对码完成配对即可进入大厅。
2. 游戏中长按手柄 **`Start + Select`**（或 **`R3 + Select`**）约 2 秒即可退出当前游戏并返回大厅。

## 安全说明

- Wolf 容器需要挂载 `/var/run/docker.sock` 才能为每次串流会话启动游戏容器，这相当于宿主机的 root 权限。请只运行可信镜像，不要把 Wolf 的端口直接暴露到公网（远程游玩建议通过 VPN / Tailscale 等方式）。
- 游戏容器以 `seccomp=unconfined`、`apparmor=unconfined` 并附加 `MKNOD` 权限运行，用于在容器内创建 Steam Input 虚拟手柄设备节点与运行 Wine / 模拟器；配置位于 [config/wolf/profile.toml](config/wolf/profile.toml)。
- `docker-compose.yml` 中的容器名 `moondock-wolf` 用于 Wolf 定位自身挂载，修改时请同时设置环境变量 `MOONDOCK_CONTAINER_NAME`。

## 升级

修改 `.env` 中的 `MOONDOCK_VERSION`（或保持 `latest`）后执行 `docker compose pull && docker compose up -d`。Wolf 启动时会把 `config.toml` 中的 MoonDock 应用与 `[gstreamer]` 编码设置同步为新版模板，已配对的客户端与其他应用会保留，旧文件备份为 `config.toml.bak`。如果手动修改过 `[gstreamer]`，可设置环境变量 `MOONDOCK_SYNC_GSTREAMER=0` 保留。

## 目录说明

- **主机 ROM**：放入 `roms/<平台>/`（如 `FC`、`GBA`、`NDS`、`PS1`、`PSP`、`PS2`、`3DS`、`Wii`、`Switch`）
- **Windows 本地游戏**：放入 `library/Windows/<游戏名>/`（需转区/特殊配置的作品也可放 `library/Galgame/<游戏名>/`）
- **封面与简介**：放入 `covers/<平台>/`（可选，未提供时自动排版生成默认封面）
- **BIOS 与密钥**：PS2 BIOS 放 `library/BIOS/pcsx2/bios/`（无 BIOS 时自动回退免 BIOS 核心）；Switch `prod.keys` 放 `library/BIOS/Switch/keys/`

## 文档与许可

- 进阶配置指南（Wine 参数、Switch 按键/画质、封面与 NDS / PS1 说明）：[docs/CONFIG.md](docs/CONFIG.md)
- 第三方组件来源与许可清单：[docs/THIRD_PARTY.md](docs/THIRD_PARTY.md)
- 本仓库整合代码基于 [MIT License](LICENSE) 开源，不包含任何游戏 ROM、BIOS 或设备密钥文件。
