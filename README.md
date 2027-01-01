# 小米小爱触屏音箱 LX04：屏幕花屏（看不清）时刷入 root 与 ADB 全过程

> 适用设备：**小米小爱触屏音箱 LX04**（MT8167A / eMMC M62704 / 无电池 5V2A / Micro-USB）
> 目标：屏幕花屏看不清、无法在屏幕上操作 → 仍把设备刷成 **带 Magisk root 和 USB ADB（免屏幕授权）** 的状态，再通过 ADB 完成初始化、联网、绑定小爱账号，使“小爱同学”语音可用。
> 全部脚本与资料都在当前仓库里，**不需要任何别处的文件**。

> 本文档是记录个人刷机 LX04 的记录，因过程漫长花费 token 不少，值得记录下来，有需要的朋友可以参考。
> 建议全程由 Agent 来操作，个人来操作太繁琐了。
> 声明：这只是个人操作的记录，仅供参考，不对其他人的操作负责。仓库使用 MIT 授权。

## 1. 最终能得到什么

| 项目 | 结果 |
|---|---|
| 系统 | 国行 LX04，Android 8.1.0（`ro.product.model=LX04`） |
| root | `adb shell id` → `uid=0(root)`；Magisk 26.1（`su -c id` → `u:r:magisk:s0`） |
| ADB | USB 直接 `adb devices` 显示 `device`，**不需要在屏幕上点“允许”** |
| 关键属性 | `ro.secure=0`、`ro.adb.secure=0`、`ro.debuggable=1`、`persist.sys.usb.config=adb` |
| 联网/语音 | 连上 2.4GHz Wi‑Fi；用「小米音箱」App 绑定小米账号后，**“小爱同学”语音唤醒可用** |
| 屏幕 | 仍然花屏（这是屏幕硬件故障，和本流程无关；本流程的目标就是绕开屏幕） |

## 2. 工作原理（先看懂这一段）

1. **为什么不能走正常路**：LX04 原厂默认没有 ADB、没有 root，USB 只出 MTP；开发者选项和“允许 USB 调试”都要在屏幕上点。屏幕花屏后这条路完全走不通。
2. **BROM 绕过屏幕**：MTK 芯片有 BROM 模式（USB `0E8D:0003`）。断电→按住顶部“音量+”→插线就能进，跟屏幕无关。用 mtkclient 走 BROM 可以读写整块 eMMC。
3. **在 boot 里预打 Magisk**：先备份设备原厂分区；再用 Magisk 26.1 处理 `boot_a`/`boot_b`（打补丁，并把内核 `skip_initramfs` 改成 `want_initramfs`，让内核走 ramdisk 启动 Magisk）。
4. **ADB 授权为什么必须改 system 分区**：LX04 是 **legacy SAR（system-as-root）**，启动后 `/` 其实是 system 分区；`adbd` 只认 `/adb_keys`。把 `/adb_keys` 放到 boot overlay 的临时文件系统里，SELinux 下 `adbd` 读不到；直接改 system 分区里的 `/adb_keys` 才有效。
5. **只写 system 的 7 组 4K 块**：用 `debugfs` 把 `/adb_keys`（原厂 3 个公钥 + 你的公钥）和 `/system/etc/prop.default`（`ro.secure=0` 等）写进 system 的 ext4 镜像，`e2fsck` 检查后与原厂逐 4K 块比对，只有 7 组差异（每槽 40960 字节）。BROM 只写这些小块，不重写 896MB 整个分区。
6. **ADB 接管初始化**：`adb shell input tap` 配合 `screencap`/`uiautomator dump` 可以在无屏时点过“使用条款、选择网络”等界面；最后用手机 App 完成账号绑定。

## 3. 环境与准备

- **Windows 电脑**，Python 3.12（`py -3.12` 可用）。
- **WSL（Linux）**，含 `debugfs`、`e2fsck`（修改 system 镜像用）。可在 WSL 里执行 `sudo apt-get install e2fsprogs`。
- **一个带数据传输的 Micro-USB 线**（只充电的线不行）。
- 本仓库自带：
  - `scripts/`：全部操作脚本
  - `tools/magisk/`：Magisk 26.1 的 `magiskboot_x64`、`magiskinit`、`magisk32.xz`、`stub.apk`、`stub.xz`
  - `tools/win_dll/`：mtkclient 需要的 Windows `libusb-1.0.dll` / `libusb32-1.0.dll`
  - `artifacts/`：LX04 主/备份 GPT、system 差异块（不含含公钥那块）、prop/rc 模板、脱敏的 Wi‑Fi 示例
  - `evidence/`：本次实际操作的截图、日志与界面结构记录
- 需要下载（`scripts/get_tools.ps1` 会自动完成）：
  - [mtkclient v2.1.4.1](https://github.com/bkerler/mtkclient/releases/tag/v2.1.4.1)（GPL‑3.0）
  - [Google platform-tools（adb）](https://dl.google.com/android/repository/platform-tools-latest-windows.zip)
  - [Magisk v26.1 APK](https://github.com/topjohnwu/Magisk/releases/tag/v26.1)（GPL‑3.0，root 后在设备上安装）
- 手机端 App：**「小米音箱」（原小爱音箱）**，用于配网与绑定（后续步骤必需）。
  - 安卓：[小米应用商店 · 小米音箱](https://app.mi.com/details?id=com.xiaomi.mico)（包名 `com.xiaomi.mico`）
  - iOS：[App Store · 小米音箱](https://apps.apple.com/app/id1270594280)
  - 小米手机也可用自带应用商店搜“小爱音箱/小米音箱”。

## 4. 完整流程（一步一步）

> 每一步脚本都会**先启动再等待 BROM**；出现 `BROM/Preloader detected: 0x0003` 才开始。
> 每次进 BROM：**拔 USB 线等 ≥5 秒 → 按住顶部“音量+”不放 → 插回电脑 → 保持 8–10 秒再松开**。
> 每个脚本结束都会 **关机**（`bootmode=0`）：要开机就**拔线等 5 秒，不按任何键插回**。
> 所有命令都在仓库根目录执行；下面的 `--base .` 就是当前目录。

### 第 1 步：下载工具（只做一次）

```powershell
powershell -ExecutionPolicy Bypass -File scripts\get_tools.ps1
python -m pip install pyusb pycryptodome pycryptodomex pyserial libusb-package capstone keystone-engine unicorn
```

> 如果 BROM 一直连不上，安装 [UsbDk 1.0.22](https://github.com/daynix/UsbDk/releases)。

### 第 2 步：备份原厂（**必须做，且要妥善保存**）

```powershell
py -3.12 scripts\backup.py --base .
py -3.12 scripts\validate_backup.py --base .
```

- 备份到本目录的 `backup/`：`partitions/` 下是全部 27 个分区（`userdata` 默认跳过，可加 `--userdata` 一并备份），还有 `_gpt_primary.bin` / `_gpt_backup.bin`、`preloader_boot1.bin`、`preloader_boot2.bin`、`preloader.bin`。
- 这些是**你这一台设备独有的校准数据**（proinfo/nvram/seccfg 等），请自己妥善保存一份到 U 盘/网盘。
- 把 `backup/` 另存一份到 U 盘/网盘，之后**恢复出厂**（见 §5）全靠它。

### 第 3 步：解锁 bootloader（只需一次）

```powershell
py -3.12 scripts\unlock.py --base .
```

- 若提示 `Unlock failed`：先把 `backup/partitions/seccfg.bin`（你自己的原厂备份）写回设备再重试；`scripts/restore_stock.py` 会写回全部备份分区。

### 第 4 步：生成补丁镜像（离线，不碰设备）

```powershell
py -3.12 scripts\build_patch.py --base .
```

- 必需：`backup/partitions/boot_a.bin`、`boot_b.bin`、`system_a.bin`、`system_b.bin` 以及你自己的 **ADB 公钥**（默认 `%USERPROFILE%\.android\adbkey.pub`；没有就用 `adb keygen %USERPROFILE%\.android\adbkey` 生成）。
- 产物在 `build/`：
  - `boot_a.img`、`boot_b.img`：Magisk 补丁 boot（内置你的公钥）。
  - `block_plan.json` + `blocks/`：system 的两槽各 7 组差异块。
  - `adb_keys_new`、`prop_default_new`、`ramdisk_prop.default`：补丁用的替换文件。
- 这一步会花几分钟（生成大镜像 + e2fsck 检查）。

### 第 5 步：刷入

```powershell
py -3.12 scripts\flash_patch.py --base . --check   # 先离线校验（可选）
py -3.12 scripts\flash_patch.py --base .
```

- 一次 BROM 写入：`boot_a`、`boot_b` 各 16MB，`system_a`、`system_b` 各 7 组 4K 块（每槽 40960 字节）。约 1 分钟。

### 第 6 步：开机验证 root / ADB

拔线等 5 秒 → 不按键插回开机 → 接 USB：

```powershell
tools\platform-tools\adb.exe devices -l
tools\platform-tools\adb.exe shell id            # 期望 uid=0(root)
tools\platform-tools\adb.exe shell su -c id      # 期望 context=u:r:magisk:s0
tools\platform-tools\adb.exe shell getprop ro.secure      # 0
tools\platform-tools\adb.exe shell getprop ro.adb.secure  # 0
tools\platform-tools\adb.exe shell getprop ro.debuggable  # 1
tools\platform-tools\adb.exe shell magisk -v              # 26.1:MAGISK:R
```

若 `adb devices` 已是 `device`（不是 `unauthorized`），说明 ADB 授权修好了。

### 第 7 步（条件执行）：`/data` 挂不上 / 没有 Wi‑Fi

现象：开机后能 `adb`，但 `ls /data/adb` 不存在、`dumpsys wifi` 里没有网络，或者系统卡在引导。原因是旧 `userdata` 与当前系统加密信息不匹配。此时只格式化 userdata：

```powershell
py -3.12 scripts\format_userdata.py --base .
```

格式化后开机会自己重建。**如果第 6 步已正常（有 Wi‑Fi、能进桌面），跳过这一步。**

### 第 8 步：无屏完成初始化界面

- 看当前界面：`tools\platform-tools\adb.exe exec-out screencap -p > screen.png`
- 看界面结构：`tools\platform-tools\adb.exe shell uiautomator dump /sdcard/w.xml`，再 `tools\platform-tools\adb.exe shell cat /sdcard/w.xml`
- 点按钮：`tools\platform-tools\adb.exe shell input tap X Y`（坐标来自上面的结构/截图）
- 依次通过：**使用条款 → 选择 Wi‑Fi → “已安装，下一步”**，到“扫码激活”页
- **建议直接跳到第 9 步用 App 配网**（二维码会反复刷新、容易过期，用 App 的“网络配网”更稳）

### 第 9 步：用「小米音箱」App 配网并绑定（同时完成联网）

1. 手机安装「小米音箱」App（见 §3 下载地址），登录小米账号。
2. 按 App 提示添加设备、选择 2.4GHz Wi‑Fi（本设备只支持 2.4GHz）并输入密码。
3. 绑定成功后，设备会自动进入小爱桌面/待机时钟。
4. 直接在设备附近说 **“小爱同学”**，看是否应答（此时屏幕仍花屏，但语音能用）。

> 也可以不走 App，直接写 Wi‑Fi 配置（见 `docs/05-FAQ.md` 的 “Wi‑Fi 手工配置”）。但**绑定账号必须用 App**。

### 第 10 步（可选）：装 Magisk App

```powershell
tools\platform-tools\adb.exe install -r tools\Magisk-v26.1.apk
```

### 第 11 步：确认语音唤醒

```powershell
tools\platform-tools\adb.exe logcat -d | Select-String "wakeupDataCallback|wakeup_info"
```

喊“小爱同学”后能看到 `wakeupDataCallback: score=...` 就说明唤醒成功。

## 5. 恢复出厂 / 回退

- **恢复原厂**（把 `backup/` 里的原厂 GPT、分区、boot1/boot2 写回设备）：

```powershell
py -3.12 scripts\restore_stock.py --base . --check   # 先离线检查
py -3.12 scripts\restore_stock.py --base .
```

- 只重刷补丁（不恢复原厂）：`py -3.12 scripts\flash_patch.py --base .`
- 只想清空用户数据：`py -3.12 scripts\format_userdata.py --base .`
- 详细说明见 [docs/02-RESTORE.md](docs/02-RESTORE.md)。

## 6. 目录结构

```
lx04-screenless-root-guide/
├── README.md                  ← 本文件：完整过程（面向使用者）
├── LICENSE                    ← MIT 授权（第三方工具各自许可见 LICENSE/docs）
├── .gitignore
├── scripts/
│   ├── get_tools.ps1          下载 mtkclient、adb、Magisk APK
│   ├── run_all.ps1            一键串起全部步骤
│   ├── backup.py              备份全部所需分区（写入 backup/）
│   ├── validate_backup.py     校验备份
│   ├── unlock.py              解锁 bootloader（seccfg）
│   ├── build_patch.py         从你的备份生成 boot + system 补丁（离线）
│   ├── flash_patch.py         刷入补丁（单次 BROM）
│   ├── format_userdata.py     只格式化 userdata
│   ├── restore_para.py        只写回 para（OTA 切槽后切回完好槽）
│   └── restore_stock.py       用备份恢复原厂
├── tools/
│   ├── magisk/                Magisk 26.1 补丁工具（离线可用）
│   └── win_dll/               mtkclient 的 Windows libusb DLL
├── artifacts/
│   ├── gpt/                   LX04 主/备份 GPT
│   ├── system_keys/           prop/rc 模板 + 7 组 system 差异块（除含公钥那块）
│   ├── wifi/WifiConfigStore.xml.EXAMPLE   脱敏 Wi‑Fi 配置示例
│   └── boot/magisk_patch_config.txt       Magisk 补丁参数
├── evidence/                  本次实际操作的截图、日志、界面结构、验证记录
└── docs/                      详细文档
```

## 7. 详细文档

| 文档 | 内容 |
|---|---|
| [docs/01-PROCESS.md](docs/01-PROCESS.md) | 全过程复盘：每一步做了什么、为什么、失败过什么 |
| [docs/02-RESTORE.md](docs/02-RESTORE.md) | 恢复原厂 / 回退方法 |
| [docs/03-TOOLS.md](docs/03-TOOLS.md) | 工具与文件清单、下载地址、脚本说明 |
| [docs/04-EVIDENCE.md](docs/04-EVIDENCE.md) | 截图/日志各自证明了什么 |
| [docs/05-FAQ.md](docs/05-FAQ.md) | 常见问题与踩坑（BROM、ADB 授权、Wi‑Fi、Magisk、花屏等） |

## 8. 风险与注意

- 刷机会有变砖风险。**务必先做 `backup.py` 并把 `backup/` 另存**，`scripts/restore_stock.py` 可以恢复。
- **不要同时运行两个 mtkclient**；刷写时不要拔线、不要断电。
- 设备无电池，拔线即断电；每次进 BROM 都要“拔线 5 秒→按住音量+→插线 8~10 秒”。
- 本流程沿用“2.4GHz Wi‑Fi”限制：LX04 只支持 2.4GHz。
- 屏幕花屏是硬件问题（回刷国行后依旧），本流程不修复屏幕，只是绕开它。
- 生成的补丁里会带有你的 ADB 公钥；`backup/`、`build/` 只保留在本机即可（已在 `.gitignore` 中忽略）。
- 系统联网后可能自动 OTA 更新并把活动槽切到 B（USB 会变回 MTP、ADB 断开）；刷好补丁后建议禁用系统更新：`adb shell pm disable-user --user 0 com.xiaomi.mico.romupdate` 和 `adb shell settings put global ota_disable_automatic_update 1`（详见 FAQ §10）。
- 若 ADB 只出现几十秒就掉线（USB 变回 MTP），检查 `/data` 里持久化的 `persist.sys.usb.config` 是否为 `adb`；在 ADB 窗口内 `adb shell setprop persist.sys.usb.config adb` + `adb shell setprop sys.usb.config adb` 即可修复（详见 FAQ §9）。
