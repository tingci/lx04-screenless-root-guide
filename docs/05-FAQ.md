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

## 8. 其他

- 不要同时运行两个 mtkclient。
- 不要在刷写过程中拔线/断电。
- 改脚本路径：`--base .` 指向仓库根目录；`scripts/get_tools.ps1` 默认下载到 `tools/`。
- 构建需要 WSL 的 `debugfs`/`e2fsck`；没有 WSL 可选 Linux/macOS 环境，或在 WSL 内运行 `build_patch.py`（需把 Windows 路径换成 `/mnt/host/...`）。
- 时间不对（如停在旧年份）可能让账号/语音/证书失败：开机后先用 `adb shell date` 检查，或在设置里开自动时间。
