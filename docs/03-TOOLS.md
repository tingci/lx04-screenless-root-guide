# 03 · 工具与文件清单

> 全部在当前仓库（`lx04-screenless-root-guide/`）内。列出脚本用途、内置工具、需要下载的项及地址。

## 1. 脚本（`scripts/`）

| 脚本 | 用途 | 何时用 |
|---|---|---|
| `get_tools.ps1` | 下载 mtkclient、platform-tools、Magisk APK 到 `tools/` | 第一次 |
| `run_all.ps1` | 按顺序串起：工具→备份→解锁→构建→刷入 | 想一遍跑完 |
| `backup.py` | BROM 备份全部所需分区到 `backup/` | 第一步（必须） |
| `validate_backup.py` | 检查备份是否完整、大小是否对 | 备份后 |
| `unlock.py` | 解锁 bootloader（`seccfg unlock`） | 刷补丁前（一次） |
| `build_patch.py` | 从自己的备份生成 Magisk boot 和 system 差异块（离线） | 解锁后、刷入前 |
| `flash_patch.py` | 单次 BROM 写入 boot_a/b + system 两槽的差异块 | 构建后 |
| `format_userdata.py` | 只格式化 userdata（`/data` 挂不上时） | 开机无 Wi‑Fi/数据故障时 |
| `restore_stock.py` | 用 `backup/` 写回原厂 GPT、分区、boot1/boot2 | 需要恢复/回退时 |
| `restore_para.py` | 只写回 `para` 分区（boot 控制 / A/B 活动槽），切回完好的槽 | OTA 后 USB 变 MTP、ADB 消失时 |

> 常用参数：`--base .` 指向仓库根目录（默认就是当前目录）。`--check` 为只做离线校验（有该选项的脚本）。

## 2. 内置工具（`tools/`）

| 文件 | 作用 | 来源/许可 |
|---|---|---|
| `tools/magisk/magiskboot_x64` | 解包/重打包 boot 镜像、处理 ramdisk cpio、内核 hexpatch | Magisk v26.1，GPL‑3.0 |
| `tools/magisk/magiskinit` | Magisk 的 init（替换 boot ramdisk 的 `/init`） | 同上 |
| `tools/magisk/magisk32` 与 `magisk32.xz` | Magisk 的 32 位 main binary（`magisk32.xz` 放进 ramdisk） | 同上 |
| `tools/magisk/stub.apk` 与 `stub.xz` | Magisk stub（放进 ramdisk 的 `overlay.d/sbin/stub.xz`） | 同上 |
| `tools/win_dll/libusb-1.0.dll`、`libusb32-1.0.dll` | Windows 下 mtkclient 的 libusb 后端（`get_tools.ps1` 会复制到 mtkclient 目录） | libusb，LGPL‑2.1 |

> Magisk 补丁工具来自 Magisk v26.1（<https://github.com/topjohnwu/Magisk/releases/tag/v26.1>，GPL‑3.0）。
> `magiskboot_x64` 是 Linux 可执行文件（ELF），通过 WSL 运行；Windows 原生运行请在 WSL 内使用。

## 3. 需要下载（`get_tools.ps1` 自动完成）

| 工具 | 用途 | 下载地址 |
|---|---|---|
| mtkclient（v2.1.4.1） | BROM/DA 读写分区、解锁 | <https://github.com/bkerler/mtkclient/releases/tag/v2.1.4.1>（GPL‑3.0） |
| platform-tools（adb） | USB ADB、截图、点击、配网等 | <https://dl.google.com/android/repository/platform-tools-latest-windows.zip>（Apache‑2.0） |
| Magisk v26.1 APK | 装 Magisk App、管理 root | <https://github.com/topjohnwu/Magisk/releases/download/v26.1/Magisk-v26.1.apk>（GPL‑3.0） |

- Python 包（mtkclient 运行所需）：`pyusb`、`pycryptodome`、`pycryptodomex`、`pyserial`、`libusb-package`、`capstone`、`keystone-engine`、`unicorn`。
- `get_tools.ps1` 会把 mtkclient 解压到 `tools/mtkclient/`、platform-tools 解压到 `tools/platform-tools/`，并把 `tools/win_dll/*.dll` 复制进 mtkclient 的 Windows 目录。
- BROM 连不上时安装 UsbDk：<https://github.com/daynix/UsbDk/releases>。

## 4. 仓库内资料（`artifacts/`）

| 文件 | 用途 |
|---|---|
| `artifacts/gpt/gpt_primary_lx04.bin`（17408 字节） | LX04 主 GPT（27 分区，`alt_lba=0x70ffff`，userdata `0x43f80000`） |
| `artifacts/gpt/gpt_backup_lx04.bin`（16896 字节） | LX04 备份 GPT（entries + header，位于盘末） |
| `artifacts/system_keys/init.adb.rc` | overlay rc 模板（切 USB 为 adb、启动 adbd） |
| `artifacts/system_keys/prop_default_new` | system 的 `prop.default` 替换内容（380 字节） |
| `artifacts/system_keys/ramdisk_prop.default` | boot ramdisk 的 `prop.default` 替换内容（9056 字节） |
| `artifacts/system_keys/blocks/*.bin` | system 差异块（每槽 6 个，**不含**含公钥的 `*_blk032767_1.bin`） |
| `artifacts/wifi/WifiConfigStore.xml.EXAMPLE` | Android 8.1 Wi‑Fi shared store 脱敏模板（`YOUR_SSID`/`YOUR_PSK`） |
| `artifacts/boot/magisk_patch_config.txt` | Magisk 补丁参数（KEEPVERITY=false 等） |

> 这些 artifacts 是**参考/校验用**的（例如你 rebuild 后比对是否一致）；正常流程由 `build_patch.py` 从你的备份现场生成，**不需要手动使用这些文件**。
> 含个人公钥的块（`*_blk032767_1.bin`）以及实际 boot 镜像**不在仓库里**：boot 由你的备份+你的公钥现场生成，差异块也在 `build/blocks/` 里生成。

## 5. 证据（`evidence/`）

| 文件 | 证明 |
|---|---|
| `screenshots/01_provision_download_app.png` | 无屏下已进入配网引导（下载 App 页） |
| `screenshots/02_provision_activation_qr.png` / `03...crop` / `04...refresh` | 扫码激活页与刷新行为 |
| `screenshots/05_after_bind_tap_continue.png`、`06_...intro_skip`、`07_...launcher_home`、`08_...idle_clock` | App 配网绑定成功后进入小爱桌面/待机 |
| `logs/rollback_console.log` | 回刷/写入原厂分区的完整日志 |
| `logs/format_userdata*.log` | 格式化 userdata 的过程 |
| `logs/flash_adbfix_console.log` | 最终刷入 boot + system 差异块成功（`FLASH-ADBFIX DONE`） |
| `logs/flash_boot_console.log` | 早期只刷 boot 的对照（当时仍 unauthorized） |
| `logs/rollback_preflight_check.log` | 更新脚本后的离线预检输出 |
| `ui_dumps/01_terms.xml`、`03_provision_download_app.xml`、`04_provision_activation.xml` | 界面结构（`uiautomator`）用于无屏点击 |
| `live_checks/device_final_state.txt` | 最终实机校验结果汇总（脱敏） |
| `live_checks/device_final_state_2027-01-01.txt` | OTA 切槽后恢复的实机状态（脱敏） |
| `logs/ota_recovery_2027-01-01.log` | OTA 切槽 → 写回 para → 修 USB 配置 → 禁用 OTA 的过程日志 |

> 日志里的编号/密钥等个人标识已替换为占位符；截图是系统帧缓冲画面，不含账号或网络名。

## 6. 依赖说明

- **WSL（Linux）+ e2fsprogs**（`debugfs`/`e2fsck`）：`build_patch.py` 修改 system ext4 镜像用，`build_patch.py --check` 会检查。
- **Windows + Python 3.12**：运行全部脚本。
- **Android USB 驱动**（MTK VCOM / UsbDk）：BROM 连接用；ADB 用 Google 官方驱动。
- **不需要** root 权限的电脑环境；所有操作通过 USB 从设备外部完成。
