# Mistfield · 任务栏强调色同步

让 Windows 的任务栏 / 开始菜单强调色，跟着「Mistfield 雾域」壁纸的昼夜色板一起变化。

Wallpaper Engine 只画桌面壁纸，Windows 的任务栏是系统自己画的，两者互不相通——这个工具负责在两者之间接线：按真实时间算出当前时刻的目标强调色，写进 Windows 的强调色注册表，然后广播刷新，任务栏立刻跟着变色。

## 环境要求

- Windows 10 / 11
- Python 3.8+（单文件，仅依赖标准库）
- Wallpaper Engine（自动通过注册表与 Steam `libraryfolders.vdf` 探测 `config.json` 路径，也支持 `--we-config` 手动指定）

## 它怎么算

强调色按真实时间在 10 个关键帧之间做 OKLab 插值（和壁纸同一套小时表），颜色是照着壁纸当天的氛围手挑的：

| 时刻 | 强调色 | 对应壁纸氛围 |
| --- | --- | --- |
| 0:00 深夜 | `#2c3c5c` | 深海墨蓝 |
| 2:30 | `#26334f` | 更深的墨 |
| 4:48 | `#38507a` | 将明的蓝 |
| 6:36 | `#7c6a8e` | 灰紫晨雾 |
| 9:00 | `#4f739f` | 清透冷蓝 |
| 12:30 | `#4c76a8` | 正午亮蓝 |
| 16:00 | `#7f6f5c` | 午后暖灰 |
| 18:36 | `#9c6a58` | 黄昏陶土 |
| 20:36 | `#5a4f83` | 入夜紫 |
| 24:00 | `#2c3c5c` | 回到深夜 |

这些颜色都是偏低饱和的，和壁纸的冷灰调一致，且都控制在白字可读的对比度范围内（对白字对比 4.1–12.6），任务栏图标不会看不清。`AccentPalette` 按 Windows 规范生成 8 阶 RGBA 色板（Light3/2/1 → Base → Dark1/2/3 → 辅助色）。

## 文件

| 文件 | 说明 |
| --- | --- |
| `accent_sync.py` | 主程序（单文件，无第三方依赖） |
| `accent_original.json` | 安装时备份的原始强调色（含 DWM 与 Explorer\\Accent，卸载时用它完整还原；兼容旧版 4 键备份） |
| `accent_state.json` | 运行状态：上次同步的时刻、颜色、进程号（原子写入） |

## 安装 / 使用

```
py accent-sync/accent_sync.py --install            # 备份当前强调色 + 写开机启动项 + 立即启动
py accent-sync/accent_sync.py --status             # 查看当前强调色 / 进程存活 / 启动项
py accent-sync/accent_sync.py --once               # 按当前时间手动应用一次
py accent-sync/accent_sync.py --once --hour 6.6    # 预览某时刻的颜色，不影响常驻
py accent-sync/accent_sync.py --uninstall          # 停掉常驻 + 恢复最初备份的强调色 + 删启动项
```

若 Wallpaper Engine 装在自定义位置且自动探测未命中，可追加 `--we-config "路径\config.json"`。

装好后会写进 `HKCU\...\Run` 的启动项（`MistfieldAccentSync`），开机自动启动常驻，每 60 秒检查一次；仅当目标强调色与当前色欧氏距离 ≥ 8 且距上次写入已满 10 分钟时才写注册表并广播，避免高频触发系统主题重载。

## 它什么时候才动手

- **只在 Mistfield 是当前壁纸时才改色**：每次检查会读 Wallpaper Engine 的 `config.json`，仅检查各显示器当前的 `selectedwallpapers`（以及播放列表当前项）是否含 `mistfield`，不扫历史记录 `wallpaperconfigrecent` 或 `wproperties`。你手动换成别的壁纸，它就什么都不做，不会把你手动设的强调色顶掉。
- **壁纸要手动指定时刻时不跟随**：同步脚本只看真实时间，和壁纸「跟随系统时间」的默认模式一致。如果你把壁纸切到「手动时间」，强调色不会跟着那个手动时刻走（这个脚本不读 WE 的手动设置）。
- **常驻进程退出时自动还原**：`--uninstall` 或正常退出时，会用 `accent_original.json` 同时恢复 `DWM` 和 `Explorer\Accent` 下的强调色键值，不会把你的系统强调色留在某个变色状态。

## 改色板

`accent_sync.py` 顶部的 `ACCENT_KEYS` 就是强调色关键帧：`(小时, 颜色)`，新增/删除条目时按小时排序即可，插值自动处理。改完重跑 `--install`（或直接 `--once` 看一眼效果），常驻进程下次检查就会用新色板。

## 关于冲突

- 任务栏强调色由 Windows 系统控制，改动会影响系统里所有用强调色的元素（开始菜单高亮、窗口边框高亮等），不只是任务栏。想关掉任务栏强调色，用系统设置 → 个性化 → 颜色里的「在开始菜单和任务栏上显示强调色」开关即可，同步脚本会照常更新强调色本身。
- 直接改注册表等价于「手动选一个强调色」，Windows 设置里显示的就是当前这个颜色；这不是调用系统 API，所以如果以后微软调整强调色的存储方式，这个脚本需要相应更新。
