# 15 · 安全持久化：ADB 开机自启 与 A/B 槽首帧替换

> 真机：X7 Pro（YDPX7-6，Y02-1，固件 4.34.0，serial MFB1400010602289）。
> ADB 自启已由用户真机重启验证；本文的 A/B 切槽与 system_b 写入**没有执行**。
> 文档日期：2026-12-12。

---

## 0. 一页结论

| 需求 | 能否不重启验证 | 安全做法 | 代价/边界 |
|---|---|---|---|
| 重启后 ADB 自动回来 | 不能，必须重启一次 | 在 `/userdisk/skip_re/skip_login.sh` 的 `while true` 之前插入 S99 钩子（本文 §1，已真机验证） | 只改可写 userdisk，有备份、可回退；ADB 在开机几秒后才出现，不影响首帧 |
| 开机首帧就显示自定义 logo | 不能，必须重启 | **只能改启动时挂载的 rootfs**；本机唯一可逆路径是改**非活动 system_b** 再切槽（本文 §2） | 需要 erofs 解包/重打包、切槽、回退；没有串口时仍有变砖风险，**不是无风险** |
| 只想先看效果 | 能 | 运行时 `mount --bind` + `kill -9 miniapp` 重放（docs/14 §3） | 首帧仍是原版；重启后 bind 消失 |

**关键事实：S99 永远赶不上首帧。** `/etc/miniapp/resources/youdao_startup_logo.bmp` 在 `S01systeminit` 启动 `runDictPen` 后就被 libfalcon 读走；S99 在 S01 完成之后才跑。S99 钩子只能让 ADB 自动回来，不能换首帧。

---

## 1. ADB 开机自启（安全、可逆）

### 1.1 为什么是 S99

`/etc/init.d/S99_run_test_scripts` 在 S98usbdevice 之后后台执行 `/userdisk/skip_re/skip_login.sh`。该脚本在可写 ext4 上，适合放本地钩子。它末尾是一个死循环：

~~~sh
while true; do
  /bin/touch /tmp/.adb_auth_verified
  sleep 3
done &
~~~

所以不能 append 到文件末尾；必须在第一个 `while true; do` **之前**插入。

### 1.2 插入内容

~~~sh
# x7-adb-autostart: S99 runs after S98; re-add usb_adb_en and restart gadget
if [ ! -f /tmp/.usb_config ]; then
  cp /etc/init.d/.usb_config /tmp/.usb_config
fi
if ! grep -q '^usb_adb_en' /tmp/.usb_config 2>/dev/null; then
  echo usb_adb_en >> /tmp/.usb_config
  /usr/bin/S98usbdevice restart
fi
~~~

这段只做两件事：保证 tmpfs 里有 `usb_adb_en`，然后让 S98usbdevice 重新枚举 gadget。它不碰 rootfs、不碰 system_a/system_b、不碰 misc。

### 1.3 安装与回退

Windows 本机推荐两个 Python 工具（无注释、只用标准库；会自动找 `System\adb.exe` 和唯一在线设备）：

~~~powershell
python sdk\tools\x7_adb_autostart_enable.py
python sdk\tools\x7_adb_autostart_restore.py
~~~

- `x7_adb_autostart_enable.py`：拉取 hook，只在第一个 `while true; do` 前插入；备份为 `.bak.adbautostart.<时间戳>`；`sh -n` 后原子替换；重复运行输出 already installed。默认只写下一次开机，`--now` 才立刻启用。
- `x7_adb_autostart_restore.py`：按 `# x7-adb-autostart` 标记删到对应 `fi`，备份为 `.bak.restore.<时间戳>`；默认还会从 `/tmp/.usb_config` 移除 `usb_adb_en` 并重启 gadget，当前 ADB 会断开、回到 MTP 默认；`--keep-current` 只删持久化、保留当前 ADB 到重启。

设备端 shell 脚本仍可用：`sdk/tools/enable_adb_on_boot.sh`。

~~~powershell
adb shell "mkdir -p /userdata/tmp_x7"
adb push sdk\tools\enable_adb_on_boot.sh /userdata/tmp_x7/
adb shell "sh /userdata/tmp_x7/enable_adb_on_boot.sh"
~~~

设备端 shell 脚本行为：

1. 备份 `/userdisk/skip_re/skip_login.sh` 为 `skip_login.sh.bak.<时间戳>`；
2. 用 awk 只在第一个 `^while true; do` 前插入一次，标记 `# x7-adb-autostart`；
3. `sh -n` 语法检查，失败不替换；
4. 原子 mv；重复运行输出 already installed。

回退：用 `x7_adb_autostart_restore.py --keep-current` 精确删块，或把 `.bak.*` 覆盖回去。只删块只影响下次开机；Python restore 默认会立即关闭当前 ADB（`--keep-current` 可保留）。

### 1.4 风险与验证

- 最坏情况是钩子写错，S99 的 skip_login.sh 没跑完；MTP 仍在，设置里仍可手动开 ADB，**不是变砖**。
- 重启前先 `adb shell "sh -n /userdisk/skip_re/skip_login.sh"`。
- 重启后等 10-20 秒再 `adb devices`；S99 在启动后段，本来就会晚几秒。
- 2026-12-12 20:34 已在真机安装：备份 `/userdisk/skip_re/skip_login.sh.bak.20261212203433`，`sh -n` 通过。用户随后重启验证：**ADB 在 S99 后自动出现，钩子生效**。设备端 shell 脚本此前在本地 mock 上验证过插入与幂等。

---

## 2. 首帧 logo：为什么只能动 rootfs

### 2.1 启动链里谁在读 logo

`/etc/init.d/S01systeminit` 的 `application_init_with_fb` 先 `guardian_run /usr/bin/runDictPen`，再等 `/tmp/MiniappCreateFinishFlag=Finish`；`runDictPen` 启动 `/usr/bin/miniapp`。libfalcon 里的路径是硬编码：

~~~
/etc/miniapp/resources/youdao_startup_logo.bmp
/etc/miniapp/resources/boot_animation/%d.bmp
/etc/miniapp/resources/youdao_ota_logo.bmp
~~~

本机没有 `resource` 分区；`boot_a` 是 FIT，里面能查到 `logo_kernel.bmp` 的名字，但没有有效 BMP 数据。**从当前镜像看**，U-Boot/内核阶段没有可替换的位图；设备上实际显示的有道 logo 由 miniapp 从 `/etc/miniapp/resources` 读取。

### 2.2 为什么用户态钩子都不行

| 位置 | 结果 |
|---|---|
| `/userdisk/skip_re/skip_login.sh`（S99） | 太晚，首帧已经显示 |
| `/etc/fstab` | 在 erofs 上只读；S01 mountall 只读它，无法加 bind |
| `/oem/secondary/etc/miniapp/resources` | 只有 fonts/local_packages/presetpkgs，没有 logo；且 /oem 在只读 rootfs 上 |
| `/userdata/miniapp/resources/env.json` | app 偏好，不含 logo 路径 |
| `chmod` / `mount -o remount,rw /` | chmod 只改 inode 权限位；erofs 本身无写支持，remount rw 也失败 |
| `mount --bind` + `kill miniapp` | 只能重放，首帧仍是原版 |

### 2.3 A/B 布局（真机）

| 分区 | 设备 | 说明 |
|---|---|---|
| system_a | /dev/mmcblk0p10 | 当前 rootfs，erofs ro；cmdline root=/dev/mmcblk0p10 |
| system_b | /dev/mmcblk0p11 | 非活动槽，erofs；当前未挂载 |
| boot_a / boot_b | p7 / p8 | FIT |
| misc | p5 | A/B 槽元数据 |
| userdata | p12 | ext4 rw，/userdata |
| userdisk | p13 | ext4 rw，/userdisk |

`update_engine --misc=display` 实测（2026-12-12）：

~~~
slot.[0]->priority = 15
slot.[0]->successful_boot = 0
slot.[0]->tries_remaining = 3
slot.[1]->priority = 14
slot.[1]->successful_boot = 0
slot.[1]->tries_remaining = 3
last_boot : 0
~~~

当前 `slot_info.sh` 只有 `_a`。U-Boot 的 `bootcmd` 在启动失败时会 `boot_ab_decrease_tries`，tries 用完再走 recovery；这是 A/B 的回退基础。

### 2.4 唯一可逆的首帧方案（未执行）

思路：**A 槽完全不碰，只改 B 槽，然后让 U-Boot 下次启动 B。** 如果 B 有问题，U-Boot 的 tries 回退或 recovery 还能回 A。

步骤：

1. **确认 B 不是当前槽**：`update_engine --misc=display` 的 `last_boot`/slot 与 cmdline `slot_suffix=_a` 一致；`mount` 里没有 p11。
2. **先备份 B**：`dd if=/dev/block/by-name/system_b of=/userdisk/system_b.img bs=4M`，记录 sha256。
3. **在 PC/WSL 解包 B**：用 erofs-utils 的 `dump.erofs`/`fsck.erofs --extract`；先 `dump.erofs -s` 记录 block size、压缩算法、UUID、feature。
4. **只替换资源**：把新图按 docs/14 §3 做成 936×280 + 底部 8 行黑 + BGRA 的 936×288 裸 buffer，替换 `etc/miniapp/resources/youdao_startup_logo.bmp`（和可选的 boot_animation 帧）。保留原文件权限/所有者。
5. **重打包**：`mkfs.erofs` 用与步骤 3 相同的 block size/压缩/UUID 参数生成新 B 镜像；不要改分区大小。
6. **验证镜像**：`fsck.erofs -n`、只读挂载、对比文件清单与关键文件 sha256；确认 BMP 大小仍是 1,078,272 或与目标文件一致。
7. **写回 B**：把新镜像写到 p11（只写非活动 B），写完 `sync`；再次 `dd` 读回比对 sha256。
8. **切槽**：`update_engine --misc=other`（帮助文本：Setting another partition to bootable），然后重启。重启后先看首帧；如果 B 起不来，tries 回退 A。
9. **确认成功后再标记**：B 正常启动并 ADB 可用后，`update_engine --misc=now` 把当前槽标记为 bootable；在确认前不要标记。

回退：

- B 能启动且有 ADB：`update_engine --misc=other` 把 A 设为另一槽，重启回 A；
- B 起不来：等 tries 用完自动回 A，或 recovery/串口；
- 不要用 `--misc=clear` 清槽，也不要连续 kill miniapp（docs/12 §2.4 会触发 reboot）。

### 2.5 这个方案为什么仍不能叫“绝对安全”

- 设备上没有 `mkfs.erofs`/`dump.erofs`；要在 WSL/PC 上做，重打包参数错会导致 B 不可启动。
- 切槽写的是 `misc`，如果 `update_engine --misc=other` 的语义与预期不同，可能下次仍启动 A 或进入 recovery。
- 没有串口时，B 起不来只能靠 A/B tries 自动回退；如果回退也失败，需要 RKDevTool/Maskrom。
- B 和 A 的 UUID 相同（真机 blkid 都是 5b5ada09-...），重打包时必须保留 UUID，否则挂载/校验可能失败。

因此：**ADB 自启用 §1，是安全的；首帧 logo 用 §2，是“A 槽不动 + 可回退”的相对安全，不是无风险。** 如果只是开发期看效果，继续用 docs/14 的 bind mount + reload；不要为了看 logo 直接 remount 根分区。

---

## 3. 推荐顺序

1. 先装 §1 的 ADB 钩子（已装，待重启验证），重启一次，确认 `adb devices` 能自动回来；这一步不影响 logo，也不动 rootfs。
2. ADB 有保障后，再考虑 §2：先只 dump B、解包、重打包一个**不改内容**的 B 镜像并写回、切槽，验证 A/B 切换本身能回退；
3. 最后才替换 logo 文件，重复切槽验证。不要第一步就改图。

---

## 4. 相关文档

- `13-device-info-power-and-miniapp.md` §4：ADB 失联根因、S99 钩子、手动恢复。
- `14-pen-scan-led-boot-and-startup.md` §3：BMP/BGRA、bind mount + reload、开机流程。
- `02-package-format-and-install.md`：app 的 A/B 双槽（与本文 rootfs A/B 不是同一层）。
- `12-launcher-power-and-debugging.md` §2.4：连续 kill miniapp 触发 `--misc=clear; reboot` 的已知变砖路径。

---

修订：2026-12-12 初稿；ADB 钩子已安装未重启验证；未在真机执行切槽/写 system_b。