# -*- coding: utf-8 -*-
"""
Mistfield 雾域 · 任务栏强调色同步
=================================
让 Windows 的「任务栏 / 开始菜单强调色」跟着 Mistfield 壁纸的昼夜色板走。

机制：
  按真实时间在 10 个强调色关键帧之间做 OKLab 插值，得到当前时刻的目标强调色，
  写入 Windows 的强调色注册表（DWM AccentColor / ColorizationColor /
  Explorer Accent AccentPalette），然后广播 WM_DWMCOLORIZATIONCOLORCHANGED 和
  WM_SETTINGCHANGE，任务栏会立即跟着变色。

只在检测到 Mistfield 壁纸是当前壁纸时才改色：读 Wallpaper Engine 的 config.json，
仅检查当前各显示器 selectedwallpapers 中的 file 是否含有 mistfield（不扫历史记录），
否则不做任何改动（你手动换的强调色不会被动）。

用法：
  accent_sync.py --once              按当前时间应用一次
  accent_sync.py --once --hour 6.6   按指定时刻应用一次（预览用，不影响常驻）
  accent_sync.py --run               常驻循环，每 60 秒检查一次（配合启动项/计划任务）
  accent_sync.py --install           备份当前强调色 + 写开机启动项 + 立即启动
  accent_sync.py --uninstall         结束常驻进程 + 恢复最初备份的强调色 + 删除启动项
  accent_sync.py --status            查看状态（当前强调色 / 是否同步中 / 启动项）
"""

import argparse
import ctypes
import json
import math
import os
import re
import subprocess
import sys
import time
import winreg

HWND_BROADCAST = 0xFFFF
WM_SETTINGCHANGE = 0x001A
WM_DWMCOLORIZATIONCOLORCHANGED = 0x031A
SMTO_ABORTIFHUNG = 0x0002

DWM_KEY = r"Software\Microsoft\Windows\DWM"
ACCENT_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Accent"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
DEFAULT_WE_CONFIG = r"D:\Download\steamapps\common\wallpaper_engine\config.json"

DEFAULT_INTERVAL = 60          # 常驻检查间隔（秒）
MIN_APPLY_GAP = 600            # 两次实际写注册表+广播的最小间隔（10 分钟），避免高频主题重载
MIN_COLOR_DELTA = 8.0          # RGB 欧氏距离阈值，小于此值不广播（肉眼几乎无感）

DWM_VALUE_NAMES = (
    "AccentColor",
    "ColorizationColor",
    "ColorizationAfterglow",
    "AccentColorInactive",
)

ACCENT_DWORD_NAMES = (
    "AccentColorMenu",
    "StartColorMenu",
)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259
ERROR_ALREADY_EXISTS = 183

# 强调色关键帧（小时 → 强调色），与壁纸 KEYS 的小时一一对应，调色按画面氛围手挑：
# 深夜墨蓝 → 日出灰紫 → 正午清蓝 → 午后暖灰 → 黄昏陶土 → 入夜紫。
ACCENT_KEYS = [
    (0.0,  "#2c3c5c"),
    (2.5,  "#26334f"),
    (4.8,  "#38507a"),
    (6.6,  "#7c6a8e"),
    (9.0,  "#4f739f"),
    (12.5, "#4c76a8"),
    (16.0, "#7f6f5c"),
    (18.6, "#9c6a58"),
    (20.6, "#5a4f83"),
    (24.0, "#2c3c5c"),
]

SELF = os.path.abspath(__file__)
STATE_FILE = os.path.join(os.path.dirname(SELF), "accent_state.json")
BACKUP_FILE = os.path.join(os.path.dirname(SELF), "accent_original.json")
RUN_ENTRY = "MistfieldAccentSync"


# --------------------------------------------------------------------------- #
# 工具函数：JSON 原子读写 / 自动发现 WE 配置 / 进程存活检测
# --------------------------------------------------------------------------- #
def _load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save_json_atomic(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def find_we_config():
    """自动探测 Wallpaper Engine 的 config.json，失败时回退到 DEFAULT_WE_CONFIG。"""
    # 1. 注册表直接记录的安装目录
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\WallpaperEngine") as k:
            install_dir, _ = winreg.QueryValueEx(k, "installDirectory")
            if isinstance(install_dir, str) and install_dir:
                cand = os.path.join(install_dir, "config.json")
                if os.path.isfile(cand):
                    return cand
    except OSError:
        pass

    # 2. 通过 Steam 安装目录和 libraryfolders.vdf 枚举所有库
    steam_roots = []
    for root, subkey, val_name in (
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
    ):
        try:
            with winreg.OpenKey(root, subkey) as k:
                steam_path, _ = winreg.QueryValueEx(k, val_name)
                if isinstance(steam_path, str) and steam_path:
                    norm = os.path.normpath(steam_path)
                    if norm not in steam_roots:
                        steam_roots.append(norm)
        except OSError:
            pass

    libs = []
    seen = set()
    for sr in steam_roots:
        key = sr.lower()
        if key not in seen:
            seen.add(key)
            libs.append(sr)
        vdf = os.path.join(sr, "steamapps", "libraryfolders.vdf")
        try:
            with open(vdf, encoding="utf-8", errors="ignore") as f:
                text = f.read()
            for raw_lib in re.findall(r'"path"\s+"([^"]+)"', text):
                lib = os.path.normpath(raw_lib.replace("\\\\", "\\"))
                lkey = lib.lower()
                if lkey not in seen:
                    seen.add(lkey)
                    libs.append(lib)
        except OSError:
            pass

    for lib in libs:
        cand = os.path.join(lib, "steamapps", "common", "wallpaper_engine", "config.json")
        if os.path.isfile(cand):
            return cand

    # 3. 兜底默认值
    return DEFAULT_WE_CONFIG


def is_pid_running(pid):
    """检查指定 PID 的进程是否仍在运行。"""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return False
    try:
        exit_code = ctypes.c_ulong(0)
        if k32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            return exit_code.value == STILL_ACTIVE
        return False
    finally:
        k32.CloseHandle(handle)


# --------------------------------------------------------------------------- #
# 颜色数学
# --------------------------------------------------------------------------- #
def _cbrt(x):
    """兼容 Python 3.8+ 的立方根。"""
    return math.copysign(abs(x) ** (1.0 / 3.0), x)


def srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def linear_to_srgb(c):
    return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1 / 2.4)) - 0.055


def hex_to_rgb(h):
    n = int(h.strip().lstrip("#"), 16)
    return ((n >> 16) & 255, (n >> 8) & 255, n & 255)


def rgb_to_hex(rgb):
    return "#%02x%02x%02x" % tuple(int(round(c)) for c in rgb)


def linear_to_oklab(r, g, b):
    l = 0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b
    m = 0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b
    s = 0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b
    l_, m_, s_ = _cbrt(l), _cbrt(m), _cbrt(s)
    return (
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
    )


def oklab_to_linear(L, a, b):
    l_ = L + 0.3963377774 * a + 0.2158037573 * b
    m_ = L - 0.1055613458 * a - 0.0638541728 * b
    s_ = L - 0.0894841775 * a - 1.2914855480 * b
    l, m, s = l_ ** 3, m_ ** 3, s_ ** 3
    return (
        4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
        -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
        -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s,
    )


def _clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def _interp(keys, hour):
    """keys: [(hour, hex)] 按小时排序，小时在 0..24 循环；返回 OKLab 插值后的 RGB。"""
    hour = hour % 24.0
    for i in range(len(keys) - 1):
        a_h, a_c = keys[i]
        b_h, b_c = keys[i + 1]
        if a_h <= hour <= b_h:
            span = max(1e-6, b_h - a_h)
            t = _clamp((hour - a_h) / span, 0.0, 1.0)
            t = t * t * (3 - 2 * t)
            la = linear_to_oklab(*(srgb_to_linear(c / 255) for c in hex_to_rgb(a_c)))
            lb = linear_to_oklab(*(srgb_to_linear(c / 255) for c in hex_to_rgb(b_c)))
            lab = tuple(la[k] + (lb[k] - la[k]) * t for k in range(3))
            rgb = oklab_to_linear(*lab)
            return tuple(_clamp(linear_to_srgb(_clamp(c, 0.0, 1.0)) * 255, 0, 255) for c in rgb)
    raise ValueError("hour out of range")


def accent_for_hour(hour):
    return _interp(ACCENT_KEYS, hour)


# --------------------------------------------------------------------------- #
# 注册表读写
# --------------------------------------------------------------------------- #
def accent_palette_bytes(rgb):
    """按 Windows 规范生成 8 阶 RGBA 色板：Light3/2/1 → Base → Dark1/2/3 → DarkAccent。"""
    r, g, b = rgb
    colors = []
    # Light3 / Light2 / Light1：向白色混合
    for w in (0.55, 0.35, 0.18):
        colors.append((r + (255 - r) * w, g + (255 - g) * w, b + (255 - b) * w))
    # Base
    colors.append((r, g, b))
    # Dark1 / Dark2 / Dark3
    for f in (0.80, 0.62, 0.45):
        colors.append((r * f, g * f, b * f))
    # 第 8 槽辅助色
    colors.append((r * 0.72, g * 0.72, b * 0.72))

    out = bytearray()
    for cr, cg, cb in colors:
        out += bytes((_clamp(int(round(c)), 0, 255) for c in (cr, cg, cb))) + b"\xff"
    return bytes(out)


def current_registry_rgb():
    """读取 HKCU\\Software\\Microsoft\\Windows\\DWM\\AccentColor 并解包为 (r, g, b)。"""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, DWM_KEY) as k:
            abgr, _ = winreg.QueryValueEx(k, "AccentColor")
            abgr = int(abgr) & 0xFFFFFFFF
            return (abgr & 0xFF, (abgr >> 8) & 0xFF, (abgr >> 16) & 0xFF)
    except OSError:
        return None


def read_accent():
    out = {}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, DWM_KEY) as k:
        for name in DWM_VALUE_NAMES:
            try:
                v, _ = winreg.QueryValueEx(k, name)
                out[name] = int(v)
            except FileNotFoundError:
                pass
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ACCENT_KEY) as k:
            for name in ACCENT_DWORD_NAMES:
                try:
                    v, _ = winreg.QueryValueEx(k, name)
                    out[name] = int(v)
                except FileNotFoundError:
                    pass
            try:
                pal, _ = winreg.QueryValueEx(k, "AccentPalette")
                if isinstance(pal, (bytes, bytearray)):
                    out["AccentPaletteHex"] = bytes(pal).hex()
            except FileNotFoundError:
                pass
    except FileNotFoundError:
        pass
    return out


def apply_accent(rgb):
    r, g, b = (int(round(c)) for c in rgb)
    accent_abgr = 0xFF000000 | (b << 16) | (g << 8) | r
    coloriz = 0xC4000000 | (r << 16) | (g << 8) | b
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, DWM_KEY, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "AccentColor", 0, winreg.REG_DWORD, accent_abgr & 0xFFFFFFFF)
        winreg.SetValueEx(k, "ColorizationColor", 0, winreg.REG_DWORD, coloriz & 0xFFFFFFFF)
        winreg.SetValueEx(k, "ColorizationAfterglow", 0, winreg.REG_DWORD, coloriz & 0xFFFFFFFF)
        try:
            winreg.SetValueEx(k, "AccentColorInactive", 0, winreg.REG_DWORD, accent_abgr & 0xFFFFFFFF)
        except OSError:
            pass
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ACCENT_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, "AccentPalette", 0, winreg.REG_BINARY, accent_palette_bytes(rgb))
            winreg.SetValueEx(k, "AccentColorMenu", 0, winreg.REG_DWORD, accent_abgr & 0xFFFFFFFF)
            winreg.SetValueEx(k, "StartColorMenu", 0, winreg.REG_DWORD, accent_abgr & 0xFFFFFFFF)
    except FileNotFoundError:
        pass
    broadcast()


def broadcast():
    u32 = ctypes.windll.user32
    u32.SendMessageTimeoutW(HWND_BROADCAST, WM_DWMCOLORIZATIONCOLORCHANGED, 0, 0,
                            SMTO_ABORTIFHUNG, 1000, None)
    u32.SendMessageTimeoutW(HWND_BROADCAST, WM_SETTINGCHANGE, 0, ctypes.c_wchar_p("ImmersiveColorSet"),
                            SMTO_ABORTIFHUNG, 1000, None)


def restore_accent(snapshot):
    if not isinstance(snapshot, dict):
        return
    # 1. 恢复 DWM 键
    for name in DWM_VALUE_NAMES:
        if name not in snapshot:
            continue
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, DWM_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, int(snapshot[name]) & 0xFFFFFFFF)
        except OSError as e:
            print("restore %s failed: %s" % (name, e))

    # 2. 恢复 Explorer\Accent 键（兼容旧版只有 4 个 DWM 键的备份文件）
    base_abgr = snapshot.get("AccentColor")
    accent_dwords = {}
    for name in ACCENT_DWORD_NAMES:
        if name in snapshot:
            accent_dwords[name] = int(snapshot[name]) & 0xFFFFFFFF
        elif base_abgr is not None:
            accent_dwords[name] = int(base_abgr) & 0xFFFFFFFF

    pal_bytes = None
    if isinstance(snapshot.get("AccentPaletteHex"), str):
        try:
            pal_bytes = bytes.fromhex(snapshot["AccentPaletteHex"])
        except ValueError:
            pal_bytes = None
    elif base_abgr is not None:
        abgr = int(base_abgr) & 0xFFFFFFFF
        r = abgr & 0xFF
        g = (abgr >> 8) & 0xFF
        b = (abgr >> 16) & 0xFF
        pal_bytes = accent_palette_bytes((r, g, b))

    if accent_dwords or pal_bytes is not None:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, ACCENT_KEY, 0, winreg.KEY_SET_VALUE) as k:
                for name, val in accent_dwords.items():
                    winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, val)
                if pal_bytes is not None:
                    winreg.SetValueEx(k, "AccentPalette", 0, winreg.REG_BINARY, pal_bytes)
        except OSError as e:
            print("restore Explorer\\Accent failed: %s" % (e,))

    broadcast()


def current_hour():
    d = time.localtime()
    return d.tm_hour + d.tm_min / 60.0 + d.tm_sec / 3600.0


# --------------------------------------------------------------------------- #
# 状态 / 互斥
# --------------------------------------------------------------------------- #
def load_state():
    data = _load_json(STATE_FILE, {})
    return data if isinstance(data, dict) else {}


def save_state(st):
    _save_json_atomic(STATE_FILE, st)


class Mutex:
    def __init__(self, name):
        self.name = name
        self.handle = None
        self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    def acquire(self):
        self.handle = self._k32.CreateMutexW(None, False, self.name)
        err = ctypes.get_last_error()
        if not self.handle:
            return False
        if err == ERROR_ALREADY_EXISTS:
            self._k32.CloseHandle(self.handle)
            self.handle = None
            return False
        return True

    def release(self):
        if self.handle:
            self._k32.ReleaseMutex(self.handle)
            self._k32.CloseHandle(self.handle)
            self.handle = None


# --------------------------------------------------------------------------- #
# 壁纸是否在用
# --------------------------------------------------------------------------- #
def mistfield_active(we_config=None):
    """读 Wallpaper Engine 的 config.json，仅检查当前各显示器选中的壁纸是否含 mistfield。

    返回 (active, detail)：
      - (True, file_path)  当前有显示器正在使用 Mistfield
      - (False, "")        成功读到 selectedwallpapers，但均不是 Mistfield
      - (None, "")         配置文件不可读 / 解析失败 / 无 selectedwallpapers 结构
    """
    path = we_config or find_we_config()
    if not path:
        return None, ""
    cfg = _load_json(path, None)
    if not isinstance(cfg, dict):
        return None, ""

    saw_selected = False
    for user_key, user_cfg in cfg.items():
        if str(user_key).startswith("?") or not isinstance(user_cfg, dict):
            continue
        general = user_cfg.get("general")
        if not isinstance(general, dict):
            continue
        wp_cfg = general.get("wallpaperconfig")
        if not isinstance(wp_cfg, dict):
            continue
        selected = wp_cfg.get("selectedwallpapers")
        if not isinstance(selected, dict):
            continue
        saw_selected = True
        for mon_cfg in selected.values():
            if not isinstance(mon_cfg, dict):
                continue
            fp = mon_cfg.get("file")
            if isinstance(fp, str) and "mistfield" in fp.lower():
                return True, fp
            playlist = mon_cfg.get("playlist")
            if isinstance(playlist, dict):
                items = playlist.get("items")
                idx = playlist.get("index")
                if isinstance(items, list) and isinstance(idx, int) and 0 <= idx < len(items):
                    cur = items[idx]
                    if isinstance(cur, str) and "mistfield" in cur.lower():
                        return True, cur

    if saw_selected:
        return False, ""
    return None, ""


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def _rgb_dist(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def do_apply(force=False, hour=None, we_config=None, quiet=False, ignore_gap=False):
    we_config = we_config or find_we_config()
    h = current_hour() if hour is None else hour
    rgb = accent_for_hour(h)
    target_rgb = tuple(int(round(c)) for c in rgb)
    st = load_state()
    last = tuple(st.get("last_applied_rgb", []))
    active, _ = mistfield_active(we_config)
    if active is False and not force:
        if not quiet:
            print("skip  壁纸不是 Mistfield（当前强调色不动）")
        return False
    reg_rgb = current_registry_rgb()
    ref_rgb = reg_rgb if reg_rgb is not None else (last if len(last) == 3 else None)
    if ref_rgb is None:
        changed = True
    else:
        threshold = 1.0 if ignore_gap else MIN_COLOR_DELTA
        changed = _rgb_dist(ref_rgb, target_rgb) >= threshold
    now = time.time()
    gap_ok = ignore_gap or (now - st.get("last_apply_ts", 0)) >= MIN_APPLY_GAP
    if not force and (not changed or not gap_ok):
        if not quiet:
            print("skip  %.1fh -> %s (%s)" % (h, rgb_to_hex(rgb),
                                                "delta<%.0f" % MIN_COLOR_DELTA if not changed else "too fast"))
        return False
    apply_accent(rgb)
    st["last_applied_rgb"] = list(target_rgb)
    st["last_apply_ts"] = now
    st["last_applied_hour"] = h
    save_state(st)
    if not quiet:
        print("apply %.1fh -> %s" % (h, rgb_to_hex(rgb)))
    return True


def run_loop(we_config=None, quiet=False):
    we_config = we_config or find_we_config()
    print("[mistfield-accent] running, interval=%ds, config=%s" % (DEFAULT_INTERVAL, we_config))
    first_pass = True
    try:
        while True:
            try:
                do_apply(quiet=quiet, we_config=we_config, ignore_gap=first_pass)
            except Exception as e:  # 别因为一次异常就停
                print("[mistfield-accent] error: %r" % (e,))
            first_pass = False
            time.sleep(DEFAULT_INTERVAL)
    except KeyboardInterrupt:
        print("[mistfield-accent] stopped by user")


def run_entry(we_config=None):
    we_config = we_config or find_we_config()
    mutex = Mutex("MistfieldAccentSyncMutex")
    if not mutex.acquire():
        print("already running; exit")
        return 1
    rc = 0
    try:
        if not os.path.exists(BACKUP_FILE):
            snap = read_accent()
            if snap:
                _save_json_atomic(BACKUP_FILE, snap)
                print("backed up original accent: %s" % snap)
        st = load_state()
        st["pid"] = os.getpid()
        save_state(st)
        run_loop(we_config)
    except KeyboardInterrupt:
        print("[mistfield-accent] stopped by user")
    finally:
        try:
            # 常驻退出时自动恢复最初备份的强调色，不把用户的强调色留在变色状态
            if os.path.exists(BACKUP_FILE):
                snap = _load_json(BACKUP_FILE, None)
                if snap:
                    restore_accent(snap)
                    print("restored original accent")
        except Exception as e:
            print("restore failed: %r" % (e,))
        finally:
            mutex.release()
    return rc


def pythonw_path():
    """当前解释器同目录下的 pythonw.exe，避免把某个机器的安装路径写死。"""
    candidate = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return candidate if os.path.exists(candidate) else "pythonw.exe"


def install(we_config=None):
    we_config = we_config or find_we_config()
    if not os.path.exists(BACKUP_FILE):
        snap = read_accent()
        if snap:
            _save_json_atomic(BACKUP_FILE, snap)
            print("backed up original accent: %s" % snap)
    if not os.path.exists(STATE_FILE):
        save_state({})
    pyw = pythonw_path()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, RUN_ENTRY, 0, winreg.REG_SZ,
                          '"%s" "%s" --run --we-config "%s"' % (pyw, SELF, we_config))
    print("Run entry written: %s (via %s)" % (RUN_ENTRY, pyw))
    # 立即启动常驻（脱离父会话；已运行则互斥会直接退出，无副作用）
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(
        [pyw, SELF, "--run", "--we-config", we_config],
        creationflags=flags,
        close_fds=True,
    )
    print("started")
    return 0


def uninstall():
    st = load_state()
    pid = st.get("pid")
    if pid:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
    # 兜底：按命令行找
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" |"
                    " Where-Object { $_.CommandLine -like '*accent_sync.py*' } |"
                    " ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"],
                   capture_output=True)
    if os.path.exists(BACKUP_FILE):
        snap = _load_json(BACKUP_FILE, None)
        if snap:
            restore_accent(snap)
            print("accent restored")
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, RUN_ENTRY)
        print("Run entry removed")
    except FileNotFoundError:
        print("Run entry not present")
    return 0


def status(we_config=None):
    we_config = we_config or find_we_config()
    snap = read_accent()
    abgr = snap.get("AccentColor")
    rgb = "n/a"
    if abgr is not None:
        a, b, g, r = (abgr >> 24) & 0xFF, (abgr >> 16) & 0xFF, (abgr >> 8) & 0xFF, abgr & 0xFF
        if a == 0xFF:
            rgb = rgb_to_hex((r, g, b))
    st = load_state()
    last_rgb = st.get("last_applied_rgb")
    last_rgb_str = rgb_to_hex(tuple(last_rgb)) if isinstance(last_rgb, list) and len(last_rgb) == 3 else "n/a"
    pid = st.get("pid")
    alive = is_pid_running(pid)
    active, detail = mistfield_active(we_config)
    active_str = "未知 (无法读取 config.json)" if active is None else str(active)
    print("当前强调色      : %s  (%s)" % (rgb, snap))
    print("上次同步时刻    : %s" % st.get("last_applied_hour"))
    print("上次同步颜色    : %s" % last_rgb_str)
    print("常驻进程        : %s (PID=%s)" % ("运行中" if alive else "未运行", pid))
    print("WE 配置文件     : %s" % we_config)
    print("Mistfield 壁纸  : %s  %s" % (active_str, detail or ""))
    print("启动项          : %s" % ("已注册" if RUN_ENTRY in _run_names() else "未注册"))
    return 0


def _run_names():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            i = 0
            names = []
            while True:
                try:
                    name, _, _ = winreg.EnumValue(k, i)
                except OSError:
                    break
                i += 1
                names.append(name)
            return names
    except OSError:
        return []


def build_parser():
    parser = argparse.ArgumentParser(
        description="Mistfield 雾域 · Windows 任务栏强调色随昼夜时间同步工具"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="按当前或指定时间应用一次")
    mode.add_argument("--run", action="store_true", help="常驻循环运行（默认模式）")
    mode.add_argument("--install", action="store_true", help="备份当前强调色 + 写开机启动项 + 立即启动")
    mode.add_argument("--uninstall", action="store_true", help="结束常驻进程 + 恢复备份的强调色 + 删除启动项")
    mode.add_argument("--status", action="store_true", help="查看当前强调色 / 进程 / 启动项状态")
    parser.add_argument("--hour", type=float, default=None, help="指定时刻（0..24，配合 --once 预览用）")
    parser.add_argument("--we-config", dest="we_config", default=None, help="Wallpaper Engine config.json 路径")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    we_config = args.we_config or find_we_config()
    if args.once:
        do_apply(force=True, hour=args.hour, we_config=we_config)
        return 0
    if args.install:
        return install(we_config)
    if args.uninstall:
        return uninstall()
    if args.status:
        return status(we_config)
    return run_entry(we_config)


if __name__ == "__main__":
    sys.exit(main())
