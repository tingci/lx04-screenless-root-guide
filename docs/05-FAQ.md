# 05 · 常见问题与踩坑

> 覆盖：BROM 进不去、ADB 授权、Magisk、`/data` 挂不上、Wi‑Fi 配网、无屏操作、花屏。

## 1. 进 BROM

| 现象 | 处理 |
|---|---|
| 脚本一直 `waiting for BROM device`，设备正常跑系统 | 没进 BROM。确认按的是**顶部“音量+”**（中间键是电源）；先按住再插线；保持 8–10 秒；保持 USB 线是数据线 |
| 设备枚举成 `0E8D:201C`（ADB）或 `0E8D:2008`（MTP） | 那是正常开机模式，不是 BROM；拔线重新按步骤来 |
| 出现 `0E8D:0003` 但 mtkclient 连不上 | 缺 `libusb-1.0.dll`（`get_tools.ps1` 会复制到 `tools/mtkclient/mtkclient/Windows/`）；或安装 UsbDk |
| 脚本跑完设备没动静/黑屏 | 脚本结束是**关机**（`bootmode=0`），拔线 5 秒、不按键插回开机 |

## 2. ADB 授权（本流程的核心）

| 现象 | 原因 | 解决 |
|---|---|---|
| USB 是 `0E8D:201C`，但 `adb devices` 显示 `unauthorized` | `/adb_keys` 里没有你电脑的公钥 | `build_patch.py` 会自动用 `%USERPROFILE%\.android\adbkey.pub` 生成补丁；确认这个文件是你**当前**电脑的公钥（`adb keygen` 可生成） |
| 刷了 boot 但 ADB 还是 `unauthorized` | 只改了 boot/overlay，没改 system 分区的 `/adb_keys` | 必须让 `build_patch.py` 生成并写入 system 差异块（`flash_patch.py` 两槽都会写） |
| 改了 `ro.adb.secure=0` 还是不能授权 | 此固件 adbd 只认 `/adb_keys`，该属性不参与 | 用公钥文件，不要指望改属性 |
| 写 `/adb_keys` 后标签不对 | 权限/标签变了，`adbd` 读不到 | `build_patch.py` 已设置 0644 root:root + `u:object_r:adb_keys_file:s0`；不要手工改标签 |
| 极少数情况下开机失败（verity 之类） | 系统块被改 | 回 BROM 执行 `restore_stock.py` 写回原厂 |

## 3. `/data` 挂不上、没有 Wi‑Fi、没有 `/data/adb`

- 原因：`userdata` 里是旧系统的 FBE 数据，和当前 `metadata` 不匹配。
- 解决：`py -3.12 scripts\format_userdata.py --base .`（只格式化 userdata，之后开机会自己重建）。
- 判断：开机后能 `adb`、但 `ls /data/adb` 不存在、`dumpsys wifi` 显示网络为空，/ 开机卡在引导。

## 4. Wi‑Fi 手工配置（无屏、App 配网走不通时）

- 不要用 `wpa_cli` 加网络：它能连上但会被系统 WifiService 立刻断开，且重启后丢失。
- 正确做法：写框架的 `/data/misc/wifi/WifiConfigStore.xml`（shared store，权限 system:system 0600，标签 `wifi_data_file`），再重启。
- 格式要点（Android 8.1）：
  - shared store **只能**有 `NetworkList` 和 `PasspointConfigData` 两段；多写别的段会解析失败（日志 `Cannot add/update network before store is read!`）。
  - WPA2‑PSK：`AllowedKeyMgmt` 的位图字节 = `02`（`KeyMgmt.WPA_PSK` 是第 1 位）；`ConfigKey` 为 `"SSID"WPA_PSK`；`Shared` 为 `true`（否则 configKey 末尾会多 `-0`）。
- 模板：`artifacts/wifi/WifiConfigStore.xml.EXAMPLE`，把 `YOUR_SSID` / `YOUR_PSK` 换成你的（示例里 `ConfigKey` 也要同步改）：

```powershell
# 1) 修改模板后推入（临时目录）
& $adb push artifacts\wifi\WifiConfigStore.xml.EXAMPLE /data/local/tmp/wcs.xml
# 2) 替换并设置权限/标签（用 Magisk root）
& $adb shell su -c "cp /data/local/tmp/wcs.xml /data/misc/wifi/WifiConfigStore.xml; chown system:system /data/misc/wifi/WifiConfigStore.xml; chmod 600 /data/misc/wifi/WifiConfigStore.xml; restorecon /data/misc/wifi/WifiConfigStore.xml"
# 3) 重启
& $adb shell su -c reboot
```

> 更省事的办法：用手机「小米音箱」App 的“网络配网”（本流程最终就用的这个）。

## 5. 无屏操作

| 需求 | 命令 |
|---|---|
| 看当前屏幕画面 | `adb exec-out screencap -p > screen.png` |
| 看当前界面结构（文本/按钮/坐标） | `adb shell uiautomator dump /sdcard/w.xml` 然后 `adb shell cat /sdcard/w.xml` |
| 点击某坐标 | `adb shell input tap X Y` |
| 查看前台页面 | `adb shell dumpsys activity activities | findstr mResumedActivity` |

- 条款页：点“已阅读并知晓上方协议”→“同意并继续”。
- 配网页：点已连接的 Wi‑Fi，再点“已安装，下一步”。
- 开场动画页：`input tap` 屏幕中间可继续 / 点右上角“跳过”。
- 扫码页二维码会频繁刷新、且约 5 分钟过期——建议改用 App 网络配网。

## 6. Magisk

- 本设备是 32 位（armv7），patch 用 `magisk32.xz`（不是 magisk64）；`magiskboot_x64` 是给电脑 WSL 用的工具。
- 内核需要把 `skip_initramfs` 改成 `want_initramfs`（`build_patch.py` 自动做，仅 4 字节差异）；不做的话内核会跳过 ramdisk，Magisk 不生效。
- `magiskboot` 补丁后 `.backup/.magisk` 里包含 `KEEPVERITY=false`、`KEEPFORCEENCRYPT=false`、`SHA1=<原厂 boot sha1>`、`RANDOMSEED=...`。
- Magisk App 在 root 成功后再安装：`adb install -r tools\Magisk-v26.1.apk`。
- `build_patch.py` 生成的 boot 未包含可选的 `rootshell.sh`（调试用 netcat shell）；不影响 root/ADB。

## 7. “花屏”

- 回刷国行（原厂内核含面板驱动）后仍然花屏 → 屏幕/排线硬件问题。
- `screencap` 画面清晰说明系统渲染正常，问题在“帧缓冲→面板”这一段。
- 换屏可解决；不换屏也可当无屏语音/ADB 设备用（本流程即是）。

## 8. 系统自动 OTA 后 ADB 消失（切到了未打补丁的 B 槽）

**现象**：刷好补丁并正常使用一段时间后，某次开机 USB 变成 MTP（`0E8D:2008`），`adb devices` 为空。
**原因**：系统联网后 `com.xiaomi.mico.romupdate` 自动下载并应用了 OTA 更新：它把新系统写进了 B 槽并把活动槽切到了 B，而 B 槽没有打 root/ADB 补丁（`boot_a/system_a` 仍完好）。
**怎么确认**（进 BROM 只读，不改设备）：
- 读 GPT（应为 27 分区）、`boot_a/b`、`seccfg`、`para` 与 system 两槽的 7 组差异块并比对哈希。
- 典型结果：`boot_a` = Magisk 补丁版、`system_a` 7/7 匹配；`boot_b` 未知、`system_b` 0/7；`para` 与备份差 2 字节（原厂 `df de` → OTA 后 `de df`，即 A/B 槽优先级被交换）。
- 也可用 mtkclient 只读读取这些分区后自行比对 SHA256（不要写入）；用 Python 时 DA 对象属性名是 `mtk.daloader`。

**解决（不必整盘重刷）**：把 `para` 写回原厂备份，让设备从完好的 A 槽启动：
```powershell
py -3.12 scripts\restore_para.py --base . --check   # 离线检查
py -3.12 scripts\restore_para.py --base .           # 进 BROM 后只写 para（512KB）
```
脚本会先把当前 `para` 存到 `logs/para_before_restore.bin`（可逆），写完回读校验，然后关机；之后拔线等 5 秒、不按键插回开机。
> 不要用“把 B 槽也打上旧补丁块”的办法：B 槽的 `system_b` 已是 OTA 的新文件系统（超级块/位图/inode 表都变了），写旧版 7 组差异块会覆盖新元数据，可能损坏 B 槽文件系统。

## 9. A 槽启动后 ADB 只出现几十秒就断开（USB 变回 MTP）

**现象**：切回 A 槽后 `adb devices` 能短暂出现 `device`、`adb shell id` 也是 root，但几十秒后 ADB 断开，USB 变回 `0E8D:2008`；设备其实**不是崩溃重启**，日志里 `boot_complete` 正常、`UsbDeviceManager: Setting USB config to mtp`。
**原因**：`/data` 里持久化的 `persist.sys.usb.config` 被写成了 `none`，覆盖了补丁 `prop.default` 里的 `adb`，系统启动完成后按默认切成 mtp，adbd 随之停止。
**解决**：在 ADB 出现的窗口内把持久值改回 `adb`：
```powershell
adb shell setprop persist.sys.usb.config adb
adb shell setprop sys.usb.config adb
```
改完 `getprop persist.sys.usb.config` 应为 `adb`，`sys.boot_completed=1` 后 ADB 不再掉线（无需格式化 `/data`）。

## 10. 防止再次被 OTA 切槽 / 覆盖补丁

恢复 ADB 后立即禁用系统更新组件并关闭自动更新（写入 `/data`，重启仍生效）：
```powershell
adb shell pm disable-user --user 0 com.xiaomi.mico.romupdate
adb shell settings put global ota_disable_automatic_update 1
```
验证：`adb shell pm list packages -d | findstr romupdate`、`adb shell dumpsys package com.xiaomi.mico.romupdate | findstr enabled=`（应为 `enabled=3`，即 disabled-user）、`adb shell settings get global ota_disable_automatic_update`（应为 `1`）。
> 仍建议保留备份：若以后重启进了 B 槽，按 §8 再写回 `para` 即可切回 A 槽。

## 11. 其他

- 不要同时运行两个 mtkclient。
- 不要在刷写过程中拔线/断电。
- 改脚本路径：`--base .` 指向仓库根目录；`scripts/get_tools.ps1` 默认下载到 `tools/`。
- 构建需要 WSL 的 `debugfs`/`e2fsck`；没有 WSL 可选 Linux/macOS 环境，或在 WSL 内运行 `build_patch.py`（需把 Windows 路径换成 `/mnt/host/...`）。
- 时间不对（如停在旧年份）可能让账号/语音/证书失败：开机后先用 `adb shell date` 检查，或在设置里开自动时间。
