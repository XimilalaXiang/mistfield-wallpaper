# Mistfield 雾域

一套自建的 Wallpaper Engine 壁纸 + Windows 任务栏强调色同步工具，低饱和冷灰调，色彩随真实时间昼夜流动。

![Mistfield 雾域预览](wallpaper/preview.jpg)

## 包含两部分

### `wallpaper/` — Wallpaper Engine 壁纸

一个 web 类型壁纸：5 团柔光在全屏 WebGL 着色器里混成 mesh gradient，色板在 10 个昼夜关键帧之间用 **OKLab 插值**流动，色光团以分钟级周期缓慢漂移，带细颗粒（TPDF 抖动）防色带。

- 直接放进 Wallpaper Engine 的 `projects/myprojects/mistfield/`（或运行 `wallpaper/deploy.cmd` 自动探测 Steam 目录同步）即可在「已安装」里使用
- 属性面板可调：时间模式、手动时间（支持 0.1h 小数精调）、昼夜流速（支持 0.05× 小数精调）、色光漂移、扩散、颗粒、动态颗粒、暗角、亮度、饱和度
- 详见 [`wallpaper/README.md`](wallpaper/README.md)

### `accent-sync/` — 任务栏强调色同步

Wallpaper Engine 只画桌面，任务栏由 Windows 自己绘制，不会跟着壁纸变色。这个单文件工具把线接上：按真实时间算出与壁纸同节奏的目标强调色，写入 Windows 强调色注册表（含 `DWM` 与 `Explorer\Accent`）并广播刷新，任务栏立刻跟随。

- `accent-sync/accent_sync.py` 单文件、无第三方依赖（Python 3.8+），支持 `--install` / `--uninstall` / `--status` / `--once`
- 自动探测 Wallpaper Engine 的 `config.json` 路径，也支持 `--we-config` 手动指定
- 只检查各显示器当前的 `selectedwallpapers`（不扫历史记录），不会顶掉你手动设的强调色
- 详见 [`accent-sync/README.md`](accent-sync/README.md)

## 设计要点

- **色板随时间流动**：10 个关键帧（深夜墨蓝 → 晨雾灰紫 → 正午亮蓝 → 黄昏陶土 → 入夜紫），OKLab 空间插值，过渡不脏、关键帧附近多停留。
- **低饱和、可读**：强调色都卡在白字可读的对比度范围内（4.1–12.6），`AccentPalette` 按 Windows 规范生成 8 阶 RGBA 色板（Light3/2/1 → Base → Dark1/2/3 → 辅助色）。
- **性能与稳定性**：壁纸内部画布最长边压到 1600px 渲染，默认 12fps（动态颗粒关闭且漂移为 0、过渡收敛后自动降到 1fps）；支持 WebGL 上下文丢失自动恢复；页面不可见或 WE 暂停时停；没有 WebGL 时退回 CSS 渐变（1 秒低频更新）。

## 目录

```
wallpaper/        Wallpaper Engine 壁纸（index.html / style.css / main.js / project.json / preview.jpg / deploy.cmd）
accent-sync/      任务栏强调色同步（accent_sync.py）
```

## 说明

- 壁纸需要 Wallpaper Engine（Steam）；强调色同步是 Windows 10/11 功能，通过改注册表实现。
- 强调色同步只看真实时间，壁纸切到「手动时间」时强调色不跟随。
- 安装时会备份你原来的强调色，卸载时完整还原（兼容旧版 4 键备份）。

## License

[MIT](LICENSE)
