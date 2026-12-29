# Mistfield 雾域

一套自建的 Wallpaper Engine 壁纸 + Windows 任务栏强调色同步工具，低饱和冷灰调，色彩随真实时间昼夜流动。

## 包含两部分

### `wallpaper/` — Wallpaper Engine 壁纸

一个 web 类型壁纸：5 团柔光在全屏 WebGL 着色器里混成 mesh gradient，色板在 10 个昼夜关键帧之间用 **OKLab 插值**流动，色光团以分钟级周期缓慢漂移，带细颗粒防色带。

- 直接放进 Wallpaper Engine 的 `projects/myprojects/mistfield/` 即可在「已安装」里使用
- 属性面板可调：时间模式、手动时间、昼夜流速、色光漂移、扩散、颗粒、暗角、亮度、饱和度
- 详见 [`wallpaper/README.md`](wallpaper/README.md)

### `accent-sync/` — 任务栏强调色同步

Wallpaper Engine 只画桌面，任务栏由 Windows 自己绘制，不会跟着壁纸变色。这个单文件工具把线接上：按真实时间算出与壁纸同节奏的目标强调色，写入 Windows 强调色注册表并广播刷新，任务栏立刻跟随。

- `accent_sync.py` 单文件、无依赖，`--install` / `--uninstall` / `--status` / `--once`
- 只在 Mistfield 是当前壁纸时改色，不会顶掉你手动设的强调色
- 详见 [`accent-sync/README.md`](accent-sync/README.md)

## 设计要点

- **色板随时间流动**：10 个关键帧（深夜墨蓝 → 晨雾灰紫 → 正午亮蓝 → 黄昏陶土 → 入夜紫），OKLab 空间插值，过渡不脏、关键帧附近多停留。
- **低饱和、可读**：强调色都卡在白字可读的对比度范围内（4.1–12.6），任务栏图标不会糊。
- **性能**：壁纸内部画布最长边压到 1600px 渲染，30fps，页面不可见时停；没有 WebGL 时退回 CSS 渐变。

## 目录

```
wallpaper/        Wallpaper Engine 壁纸（index.html / main.js / project.json / preview.jpg）
accent-sync/      任务栏强调色同步（accent_sync.py）
```

## 说明

- 壁纸需要 Wallpaper Engine（Steam）；强调色同步是 Windows 功能，通过改注册表实现。
- 强调色同步只看真实时间，壁纸切到「手动时间」时强调色不跟随。
- 安装时会备份你原来的强调色，卸载时还原。
