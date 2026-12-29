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
确认任一显示器选中的壁纸里含有 mistfield，否则不做任何改动（你手动换的强调色不会被动）。

用法：
  accent_sync.py --once              按当前时间应用一次
  accent_sync.py --once --hour 6.6   按指定时刻应用一次（预览用，不影响常驻）
  accent_sync.py --run               常驻循环，每 20 秒检查一次（配合启动项/计划任务）
  accent_sync.py --install           备份当前强调色 + 写开机启动项 + 立即启动
  accent_sync.py --uninstall         结束常驻进程 + 恢复最初备份的强调色 + 删除启动项
  accent_sync.py --status            查看状态（当前强调色 / 是否同步中 / 启动项）
"""

import ctypes
import json
import math
import os
import re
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

DEFAULT_INTERVAL = 20          # 常驻检查间隔（秒）
MIN_APPLY_GAP = 25             # 两次实际写注册表的最小间隔，避免刷得太勤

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
# 颜色数学
# --------------------------------------------------------------------------- #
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
    l_, m_, s_ = math.cbrt(l), math.cbrt(m), math.cbrt(s)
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
    """近似 Windows 的 AccentPalette：8 个 RGBA 深浅色，由强调色派生。"""
    r, g, b = rgb
    factors = (0.45, 0.55, 0.66, 0.78, 0.88, 0.94, 1.0, 0.72)
    out = bytearray()
    for f in factors:
        out += bytes((_clamp(int(round(c * f)), 0, 255) for c in (r, g, b))) + b"\xff"
    return bytes(out)


def read_accent():
    out = {}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, DWM_KEY) as k:
        for name in ("AccentColor", "ColorizationColor", "ColorizationAfterglow",
                     "AccentColorInactive"):
            try:
                v, _ = winreg.QueryValueEx(k, name)
                out[name] = int(v)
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
    for name, value in snapshot.items():
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, DWM_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, name, 0, winreg.REG_DWORD, value & 0xFFFFFFFF)
        except OSError as e:
            print("restore %s failed: %s" % (name, e))
    broadcast()


def current_hour():
    d = time.localtime()
    return d.tm_hour + d.tm_min / 60.0 + d.tm_sec / 3600.0


# --------------------------------------------------------------------------- #
# 状态 / 互斥
# --------------------------------------------------------------------------- #
def load_state():
    try:
        return json.load(open(STATE_FILE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(st):
    json.dump(st, open(STATE_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


class Mutex:
    def __init__(self, name):
        self.name = name
        self.handle = None

    def acquire(self):
        self.handle = ctypes.windll.kernel32.CreateMutexW(None, False, self.name)
        if self.handle and ctypes.windll.kernel32.GetLastError() == 183:  # 已存在
            return False
        return True

    def release(self):
        if self.handle:
            ctypes.windll.kernel32.ReleaseMutex(self.handle)
            ctypes.windll.kernel32.CloseHandle(self.handle)


# --------------------------------------------------------------------------- #
# 壁纸是否在用
# --------------------------------------------------------------------------- #
def mistfield_active(we_config=DEFAULT_WE_CONFIG):
    """读 Wallpaper Engine 的 config.json，判断任一显示器是否正用 Mistfield。"""
    try:
        cfg = json.load(open(we_config, encoding="utf-8"))
    except (OSError, ValueError):
        return None  # 读不到，无法判断
    hit = []
    stack = [cfg]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            for k, v in node.items():
                if isinstance(v, str) and "mistfield" in v.lower():
                    hit.append(v)
                else:
                    stack.append(v)
        elif isinstance(node, list):
            stack.extend(node)
    return bool(hit), (hit[0] if hit else "")


# --------------------------------------------------------------------------- #
# 主流程
# --------------------------------------------------------------------------- #
def do_apply(force=False, hour=None, we_config=DEFAULT_WE_CONFIG, quiet=False):
    h = current_hour() if hour is None else hour
    rgb = accent_for_hour(h)
    st = load_state()
    last = tuple(st.get("last_applied_rgb", []))
    active = mistfield_active(we_config)
    now = time.time()
    gap_ok = (now - st.get("last_apply_ts", 0)) >= MIN_APPLY_GAP
    changed = last != tuple(int(round(c)) for c in rgb)
    if not force and (not changed or not gap_ok):
        if not quiet:
            print("skip  %.1fh -> %s (%s)" % (h, rgb_to_hex(rgb),
                                                "same" if not changed else "too fast"))
        return False
    if active is False and not force:
        if not quiet:
            print("skip  壁纸不是 Mistfield（当前强调色不动）")
        return False
    apply_accent(rgb)
    st["last_applied_rgb"] = [int(round(c)) for c in rgb]
    st["last_apply_ts"] = now
    st["last_applied_hour"] = h
    save_state(st)
    if not quiet:
        print("apply %.1fh -> %s" % (h, rgb_to_hex(rgb)))
    return True


def run_loop(we_config=DEFAULT_WE_CONFIG, quiet=False):
    print("[mistfield-accent] running, interval=%ds" % DEFAULT_INTERVAL)
    try:
        while True:
            try:
                do_apply(quiet=quiet, we_config=we_config)
            except Exception as e:  # 别因为一次异常就停
                print("[mistfield-accent] error: %r" % (e,))
            time.sleep(DEFAULT_INTERVAL)
    except KeyboardInterrupt:
        print("[mistfield-accent] stopped by user")


def run_entry(we_config):
    if not Mutex("MistfieldAccentSyncMutex").acquire():
        print("already running; exit")
        return 1
    rc = 0
    try:
        if not os.path.exists(BACKUP_FILE):
            snap = read_accent()
            if snap:
                json.dump(snap, open(BACKUP_FILE, "w", encoding="utf-8"), indent=1)
                print("backed up original accent: %s" % snap)
        st = load_state()
        st["pid"] = os.getpid()
        save_state(st)
        run_loop(we_config)
    except KeyboardInterrupt:
        print("[mistfield-accent] stopped by user")
    finally:
        # 常驻退出时自动恢复最初备份的强调色，不把用户的强调色留在变色状态
        if os.path.exists(BACKUP_FILE):
            try:
                restore_accent(json.load(open(BACKUP_FILE, encoding="utf-8")))
                print("restored original accent")
            except Exception as e:
                print("restore failed: %r" % (e,))
    return rc


def pythonw_path():
    """当前解释器同目录下的 pythonw.exe，避免把某个机器的安装路径写死。"""
    candidate = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return candidate if os.path.exists(candidate) else "pythonw.exe"


def install(we_config=DEFAULT_WE_CONFIG):
    if not os.path.exists(BACKUP_FILE):
        snap = read_accent()
        if snap:
            json.dump(snap, open(BACKUP_FILE, "w", encoding="utf-8"), indent=1)
            print("backed up original accent: %s" % snap)
    if not os.path.exists(STATE_FILE):
        save_state({})
    pyw = pythonw_path()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, RUN_ENTRY, 0, winreg.REG_SZ,
                          '"%s" "%s" --run --we-config "%s"' % (pyw, SELF, we_config))
    print("Run entry written: %s (via %s)" % (RUN_ENTRY, pyw))
    # 立即启动常驻（已运行则互斥会直接退出，无副作用）
    import subprocess
    subprocess.Popen([pyw, SELF, "--run", "--we-config", we_config])
    print("started")
    return 0


def uninstall():
    import subprocess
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
        restore_accent(json.load(open(BACKUP_FILE, encoding="utf-8")))
        print("accent restored")
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, RUN_ENTRY)
        print("Run entry removed")
    except FileNotFoundError:
        print("Run entry not present")
    return 0


def status():
    snap = read_accent()
    abgr = snap.get("AccentColor")
    rgb = "n/a"
    if abgr is not None:
        a, b, g, r = (abgr >> 24) & 0xFF, (abgr >> 16) & 0xFF, (abgr >> 8) & 0xFF, abgr & 0xFF
        if a == 0xFF:
            rgb = rgb_to_hex((r, g, b))
    st = load_state()
    active, detail = mistfield_active()
    print("当前强调色      : %s  (%s)" % (rgb, snap))
    print("上次同步时刻    : %s" % st.get("last_applied_hour"))
    print("上次同步颜色    : %s" % rgb_to_hex(tuple(st.get("last_applied_rgb", [0, 0, 0]))))
    print("Mistfield 壁纸  : %s  %s" % (active, detail or ""))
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


def main():
    args = sys.argv[1:]
    we_config = DEFAULT_WE_CONFIG
    if "--we-config" in args:
        i = args.index("--we-config")
        we_config = args[i + 1]
        del args[i:i + 2]
    hour = None
    if "--hour" in args:
        i = args.index("--hour")
        hour = float(args[i + 1])
        del args[i:i + 2]
    cmd = args[0] if args else "--run"
    if cmd == "--once":
        do_apply(force=True, hour=hour, we_config=we_config)
        return 0
    if cmd == "--run":
        return run_entry(we_config)
    if cmd == "--install":
        return install(we_config)
    if cmd == "--uninstall":
        return uninstall()
    if cmd == "--status":
        return status()
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.exit(main())
