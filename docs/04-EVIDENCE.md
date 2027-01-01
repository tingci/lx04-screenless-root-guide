# 04 · 证据说明

> 这些截图、日志、界面结构记录，是本次在 LX04 上实际操作的产物（已脱敏：没有序列号、账号、SSID、MAC、IP、密钥）。
> 截图是 `adb exec-out screencap` 得到的**系统帧缓冲画面**——屏幕花屏时，软件读取的画面依然正常。

## 1. 截图（`evidence/screenshots/`）

| 文件 | 画面内容 | 说明 |
|---|---|---|
| `01_provision_download_app.png` | “扫码下载小爱音箱APP添加音箱 / 已安装，下一步” | 无屏下进入配网引导；此时 ADB 已可用 |
| `02_provision_activation_qr.png` | “使用小爱音箱App扫码激活音箱” + 二维码 | 扫码激活步骤 |
| `03_provision_activation_qr_crop.png` | 二维码裁剪 | 可直接给手机扫（会过期） |
| `04_provision_activation_refresh.png` | 点击二维码刷新后的页面 | 证明可手动刷新 |
| `05_after_bind_tap_continue.png` | 绑定后“轻点屏幕继续” | App 网络配网成功、进入开场 |
| `06_after_bind_intro_skip.png` | 开场教程“早上八点 / 跳过” | 无屏下用 ADB 跳过 |
| `07_after_bind_launcher_home.png` | 小爱启动器桌面（应用网格） | 已绑定并进入桌面 |
| `08_after_bind_idle_clock.png` | 待机时钟 + 天气 | 设备正常待机，语音可唤醒 |

## 2. 日志（`evidence/logs/`）

| 文件 | 内容 |
|---|---|
| `rollback_console.log` | 通过 BROM 写入原厂 GPT/分区的完整控制台日志（`ROLLBACK DONE`） |
| `format_userdata.log` / `format_userdata_console.log` | 格式化 userdata（`userdata FORMAT OK` / `FORMAT-USERDATA DONE`） |
| `flash_boot_console.log` | 早期只刷 boot 的日志（作为“只刷 boot 不能授权 ADB”的对照） |
| `flash_adbfix_lx04.log` | 最终刷写前的离线预检（boot/差异块 SHA 校验通过） |
| `flash_adbfix_console.log` | 最终单次 BROM：boot_a/b + system_a/b 各 7 组差异块，末尾 `FLASH-ADBFIX DONE` |
| `rollback_preflight_check.log` | 更新脚本后 `check` 的输出（SHA/差异块/plan 全部 OK） |

## 3. 界面结构（`evidence/ui_dumps/`）

| 文件 | 内容 |
|---|---|
| `01_terms.xml` | “使用条款”页（含“已阅读并知晓上方协议 / 同意并继续”及坐标） |
| `03_provision_download_app.xml` | 下载 App 引导页结构 |
| `04_provision_activation.xml` | 扫码激活页结构（含刷新提示） |

> 用途：在屏幕看不清时，先用 `uiautomator dump` 拿到这些节点与 `bounds`，再用 `input tap X Y` 点击。

## 4. 实机状态（`evidence/live_checks/device_final_state.txt`）

汇总了最终验证到的状态（敏感字段用 `<...>` 代替）：

- USB `0E8D:201C`，`adb devices` → `device`（不是 `unauthorized`）
- `adb shell id` → `uid=0(root) ... u:r:su:s0`；`su -c id` → `u:r:magisk:s0`
- `magisk -v` → `26.1:MAGISK:R`；`/sbin/magisk -> ./magisk32`
- `ro.product.model=LX04`、`ro.build.version.release=8.1.0`
- `ro.secure=0`、`ro.adb.secure=0`、`ro.debuggable=1`、`persist.sys.usb.config=adb`
- `/adb_keys` 2820 字节（4 行，含你的公钥），标签 `u:object_r:adb_keys_file:s0`
- `getenforce` → `Enforcing`
- Wi‑Fi 已连接（2.4GHz），可访问外网
- 账号已绑定（`type=com.xiaomi`），设备在云端 `online`
- 语音唤醒日志：`VpmService ... wakeupDataCallback: score=87.00`，`wakeup_info: type=wakeup_real, word=小爱同学`，对话流程 `result: success`

## 5. 后续事件（2027-01-01）：OTA 切槽 → 写回 para → 修回 USB 配置

- 现象：原先正常的设备重启后 USB 变 MTP（`0E8D:2008`），`adb devices` 为空。
- 只读检查（BROM，未写入）：`boot_a`/`system_a` 补丁完好（7/7 差异块匹配），`boot_b` 未知、`system_b` 0/7（OTA 写入的新系统），`para` 与备份差 2 字节（A/B 槽优先级被交换），`seccfg` 仍解锁。
- 处理：写回 `backup/partitions/para.bin`（写前先保存当前 para）、切回 A 槽 → ADB+root 恢复；随后在 ADB 窗口内把 `persist.sys.usb.config` 从 `none` 改回 `adb`（此后 ADB 不再掉线）；禁用 `com.xiaomi.mico.romupdate` 并关闭 OTA 自动更新。
- 证据：`evidence/logs/ota_recovery_2027-01-01.log`、`evidence/live_checks/device_final_state_2027-01-01.txt`。

## 6. 如何自己复现这些证据

```powershell
$adb = "tools\platform-tools\adb.exe"
& $adb devices -l
& $adb shell id
& $adb shell getprop ro.secure
& $adb exec-out screencap -p > my_screen.png          # 无屏查看当前界面
& $adb shell uiautomator dump /sdcard/w.xml           # 拿界面结构
& $adb shell cat /sdcard/w.xml > w.xml
```
