# 02 · 恢复原厂 / 回退方法

> 出现问题时，用备份把自己设备原厂的数据写回去。全部在**本目录**完成，依赖 `backup/`（自己设备做的备份）。

## 1. 什么时候用

- 刷完补丁后无法开机/系统异常，想回到刷补丁之前的状态；
- 想彻底恢复出厂（含原厂小爱固件的分区）；
- 解锁/刷写失败，想先确认“原厂状态”再重来。

## 2. 前提

- 有 `backup/`：`partitions/*.bin`（至少 `boot_a/b`、`system_a/b`、`proinfo`、`nvram`、`seccfg`、`para` 等）、`_gpt_primary.bin`、`_gpt_backup.bin`、`preloader_boot1.bin`。
- 若没有备份：先别刷；本流程的每一步都以“先备份”为前提。**没有再补做备份的机会**（设备被刷坏后只能找同型号固件）。

## 3. 恢复命令

```powershell
# 先只做离线检查
py -3.12 scripts\restore_stock.py --base . --check

# 进 BROM 后实际写回（会覆盖 GPT、所有备份分区、boot1/boot2）
py -3.12 scripts\restore_stock.py --base .
```

脚本行为（单次 BROM）：

1. 写回备份 GPT：先把备份区（entries+header）写到磁盘末尾，再写主 GPT（`_gpt_primary.bin`，0x4400 字节）。
2. 逐个写回 `backup/partitions/` 里的分区（大小按备份文件与 GPT 中分区大小取小）。
3. 写回 `preloader_boot1.bin`（eMMC boot1）与 `preloader_boot2.bin`（boot2，如果有）。
4. 关机。

完成后：**拔线等 5 秒 → 不按键插回**开机。

> 注意：`restore_stock.py` 不写 `preloader.bin`（那是给 DA 用的临时文件），恢复 preloader 用的是 `preloader_boot1.bin` / `preloader_boot2.bin`。

## 4. 恢复后还需要做的事

- 恢复的是原厂分区（含原厂 `userdata` 如果备份里有的话）；如果原 `userdata` 已格式化为空，恢复后首次开机会重建，需要重新配网。
- 原厂状态**没有 ADB、没有 root**（这就是本流程一开始的起点）。要再次拿到 root，重做 README 的第 3–5 步即可（`backup/` 还在，`build/` 可重新生成）。
- 若只是“想重新刷补丁”，不用整盘恢复：直接 `py -3.12 scripts\flash_patch.py --base .`（刷写脚本会按需重建 `build/`）。

## 5. 恢复到“有 root 但不要旧数据”

- 重新刷补丁后，如果 `/data` 挂不上：`py -3.12 scripts\format_userdata.py --base .`（只格式化 userdata）。
- 这是“保留 root、清空用户数据”的组合，适合系统能起但用户数据不兼容的情况。

## 6. 备份文件的安全

- `backup/` 含你设备的唯一数据（`proinfo`/`nvram`/`seccfg` 等），请自己妥善保存一份副本，别丢失。
