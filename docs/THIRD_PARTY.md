# 第三方组件来源与许可说明

本项目面向 Linux x86-64 双容器环境构建，集成并依赖以下上游开源与第三方组件。再次分发构建产物前，请逐项核对各组件的许可协议、署名、源代码提供及商业使用要求。

## 串流与前端基础镜像

- [Wolf](https://github.com/games-on-whales/wolf/tree/db709cfd3f0f49dfd7d00495940119309692b535) 提供 Moonlight 串流与会话管理。MIT 许可正文位于 [licenses/Wolf-MIT.txt](../licenses/Wolf-MIT.txt)。
- [Games on Whales](https://github.com/games-on-whales/gow) 提供 [Pegasus Frontend](https://github.com/mmatyas/pegasus-frontend) 应用基础环境。
- 固定引用的上游基础镜像摘要：
  - Wolf：`ghcr.io/games-on-whales/wolf@sha256:944dcff8039ba905db0c9db86bc9b049abe06a2d1d88acb1dd70665c5c31d659`
  - Pegasus：`ghcr.io/games-on-whales/pegasus@sha256:816e28f917afe138ab17cea03255207182a53404dbc9f6793ebf7e9fb98acaf9`

## 模拟器与 PC 运行组件

- [RetroArch](https://github.com/libretro/RetroArch)、[Libretro](https://github.com/libretro) 各核心、[mGBA](https://github.com/mgba-emu/mgba) 与 [Eden](https://eden-emu.dev/) 遵循各自的上游开源许可。[config/downloads.json](../config/downloads.json) 记录了核心、配套系统资源及 Eden 的下载地址与摘要。
- [Steam Linux 启动程序](https://repo.steampowered.com/steam/)、[Lutris](https://github.com/lutris/lutris)、[Wine](https://gitlab.winehq.org/wine/wine) 与 [Proton](https://github.com/ValveSoftware/Proton) 各自提供服务或运行支持。Steam 首次启动仍需下载客户端并由用户自行登录接受相关协议。
- [docs/manifests/packages-wolf.tsv](manifests/packages-wolf.tsv) 与 [docs/manifests/packages-runtime.tsv](manifests/packages-runtime.tsv) 记录原始双镜像中的 RPM 包名、许可证字段与源 RPM 名称，可结合 [Fedora 源码仓库](https://src.fedoraproject.org/) 和 [RPM Fusion](https://rpmfusion.org/) 查询。
- 第三方程序、固件（BIOS / Switch Keys）与游戏 ROM 的权利分别归原权利人所有，本仓库不包含任何游戏本体、BIOS 或密钥文件。
