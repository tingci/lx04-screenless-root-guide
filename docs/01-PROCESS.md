# 01 · 全过程复盘（为何这样做、每一步发生了什么）

> 面向 LX04 使用者。只描述与“屏幕花屏 → 获取 root/ADB → 正常使用”相关的过程。
> 时间：2026-12-28 ~ 2026-12-30。

## 0. 起点与死锁

- 国行 LX04：Android 8.1，MT8167A，eMMC M62704（`0xE2000000`）。屏幕花屏看不清。
- 原厂固件**没开 ADB、没有 root**，USB 只枚举 MTP（`0E8D:2008`）。
- 想开 ADB 要点屏幕上的“开发者选项/允许调试”，想修系统又要 ADB —— 死锁。

## 1. 破局思路

1. BROM（`0E8D:0003`）与屏幕无关：断电→按住音量+→插线。
2. mtkclient 走 BROM 读写 eMMC：**先备份**，再刷。
3. 用 Magisk 26.1 在电脑上给 `boot_a/b` 打补丁，第一次开机就带 root。
4. **ADB 授权**必须把公钥写进 **system 分区**的 `/adb_keys`（原因见 §3）。
5. 用 ADB（`input tap` + `uiautomator dump` + `screencap`）在无屏下完成初始化。

## 2. 时间线

| 阶段 | 做了什么 | 结果 |
|---|---|---|
| 备份 | `backup.py`：BROM 读全部 27 分区 + boot1/boot2 + GPT | `backup/` 就绪 |
| 解锁 | `unlock.py`：`seccfg('unlock')` | `lock_state=3`，Orange State |
| 构建 | `build_patch.py`：Magisk 补丁 boot + system 两槽各 7 组差异块 | `build/` 就绪 |
| 刷入 | `flash_patch.py`：boot_a/b + 两槽的差异块，单次 BROM | 成功 |
| 开机 | USB 出 ADB（`0E8D:201C`） | `adb devices` → `device` |
| 初始化 | `input tap` 过条款、选网 → App 网络配网绑定 | 账号在线、语音可用 |
| 数据修复 | `format_userdata.py`（在 `/data` 挂不上时） | 系统正常、Wi‑Fi 正常 |

## 3. 关键原理：为什么改 system 分区，而不是 boot overlay

1. **legacy SAR（system-as-root）**：LX04 内核 cmdline 带 `skip_initramfs`。开机时内核先跑 boot 里的 ramdisk，Magisk 把它改成 `want_initramfs` 后，Magisk init 再切换到 **system 分区的 ext4** 作为真正的 `/`。所以普通路径下的 `/adb_keys`、`/prop.default` 实际来自 system 分区。
2. **boot overlay 的 key 读不到**：Magisk 的 `overlay.d` 文件被挂在 tmpfs。SELinux enforcing 下 `adbd` 对 tmpfs 文件没有读权限；而 system 里自带的 `/adb_keys` 有 `u:object_r:adb_keys_file:s0` 标签，`adbd` 对它有读取权限（策略里 `allow adbd adb_keys_file (file (ioctl read getattr lock map open))`）。
3. **adbd 只认 `/adb_keys`**：该固件的 `adbd` 二进制里只有 `/adb_keys` 路径，且没有 `ro.adb.secure` 字符串。所以改属性（如 `ro.adb.secure=0`）不能让未授权设备变已授权，**必须把公钥放进 `/adb_keys`**。
4. **直接把公钥写进 system 的 `/adb_keys`**：用 debugfs 修改 `system_a/system_b` 镜像，保留原 inode 的标签和权限（0644 root:root，`adb_keys_file`）。同时把 `/system/etc/prop.default` 改为 `ro.secure=0 / ro.adb.secure=0 / ro.debuggable=1 / persist.sys.usb.config=adb`（保留 `system_file` 标签，0600）。
5. **只写差异块**：`debugfs` 重写文件后，`e2fsck -fn` 校验，再与原厂镜像逐 4K 块比较——只有 7 组不同（`0-1, 57-59, 96, 32767, 32825, 65534, 196608`；其中 32767 是 `/adb_keys` 的数据块，65534 是 `prop.default` 的数据块）。每槽共 40960 字节，BROM 只写这些。
6. **boot 里也做兜底**：`build_patch.py` 的 boot ramdisk 里同样放补丁版 `/adb_keys`、`/prop.default`，并加 `overlay.d/init.adb.rc`（切 USB 到 adb、启动 adbd），去掉会遮蔽 system 文件的 overlay 文件。这样两条启动路径都照顾到，但真正起作用的是 system 分区。

## 4. 失败过的做法（为什么不采用）

| 做法 | 现象 | 原因 |
|---|---|---|
| 只在 boot `overlay.d/adb_keys` 放公钥 | USB 切成 adb，但 `adb devices` 一直 `unauthorized` | overlay 在 tmpfs，SELinux 下 adbd 读不到 |
| 只把 `/adb_keys` 放 ramdisk 根目录 | 仍然 `unauthorized` | SAR 下 `/` 是 system 分区，ramdisk 根目录不是 `/` |
| 只改 `ro.adb.secure=0` / `prop.default` | 无效 | adbd 只认 `/adb_keys`，且二进制里没有该属性判断 |
| `wpa_cli` 配 Wi‑Fi | 能关联但马上断开 | 不受 Android WifiService 管理，会被框架断掉 |

## 5. 无屏初始化细节

- 初始界面是配网引导 `com.xiaomi.mico.provision`（使用条款 → 选网络 → 下载 App → 扫码激活）。
- 用 `adb exec-out screencap -p` 取画面、`uiautomator dump` 取界面节点、`input tap X Y` 点击，可以不看屏幕走完这些步骤。
- 扫码激活页的二维码会频繁自动刷新（5 分钟以上就过期），截图扫码不稳定。
- 最终用**手机「小米音箱」App 的“网络配网”**完成绑定（绑定小米账号、设备上线）。
- 绑定后设备进入小爱启动器（开场动画 → 桌面/待机时钟）；这些都是通过 ADB 点击“跳过”完成的。

## 6. 验证与结论

- `adb shell id` → root；`su -c id` → Magisk 域；`magisk -v` → Magisk 26.1。
- `ro.secure=0/ro.adb.secure=0/ro.debuggable=1/persist.sys.usb.config=adb`。
- 语音唤醒：日志里 `VpmService ... wakeupDataCallback: score=...`、`SpeechWakeup` 中存在 `wakeup_info: word=小爱同学`，随后音频/TTS 流程 `success`。
- 屏幕在回刷国行后仍然花屏 → **硬件问题**。

## 7. 后续维护：防 OTA 与恢复

- 设备联网后系统会自动 OTA 更新，把新系统写进 B 槽并切到 B 槽启动；B 槽没有补丁，于是 USB 变回 MTP、ADB 消失（`boot_a`/`system_a` 补丁仍在）。
- 确认与恢复：只读比对哈希后，用 `scripts/restore_para.py` 把 `para` 写回原厂值，切回完好的 A 槽（无需整盘重刷）。
- 切回 A 槽后若 ADB 只出现几十秒就断开：`/data` 里持久化的 `persist.sys.usb.config` 成了 `none`，在 ADB 窗口内 `setprop persist.sys.usb.config adb` 即可修复（详见 FAQ §8–§10）。
- 恢复后建议禁用 OTA：`pm disable-user --user 0 com.xiaomi.mico.romupdate` 并设置 `ota_disable_automatic_update=1`。

