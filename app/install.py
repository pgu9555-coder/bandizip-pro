#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bandizip Pro 一键安装（无需管理员权限）"""
import os, sys, shutil, subprocess, time

APP = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(APP)
DST = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "BandizipPro")
DESKTOP = os.path.join(os.path.expanduser("~"), "Desktop")
STARTUP = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup")
PYW = os.path.join(DST, "app", "python", "pythonw.exe")
PATCH = os.path.join(DST, "app", "patch.py")

DESKTOP_CMD = os.path.join(DESKTOP, "Bandizip Pro.cmd")
STARTUP_CMD = os.path.join(STARTUP, "BandizipProGuard.cmd")


def say(msg):
    print(msg, flush=True)


def run_elevated(exe, args="", wait=True):
    """以管理员身份启动（会弹 UAC），返回退出码或 None"""
    import ctypes
    SEE_MASK_NOCLOSEPROCESS = 0x00000040
    SW_SHOWNORMAL = 1

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_ulong), ("fMask", ctypes.c_ulong),
                    ("hwnd", ctypes.c_void_p), ("lpVerb", ctypes.c_wchar_p),
                    ("lpFile", ctypes.c_wchar_p), ("lpParameters", ctypes.c_wchar_p),
                    ("lpDirectory", ctypes.c_wchar_p), ("nShow", ctypes.c_int),
                    ("hInstApp", ctypes.c_void_p), ("lpIDList", ctypes.c_void_p),
                    ("lpClass", ctypes.c_wchar_p), ("hkeyClass", ctypes.c_void_p),
                    ("dwHotKey", ctypes.c_ulong), ("hIcon", ctypes.c_void_p),
                    ("hProcess", ctypes.c_void_p)]

    sei = SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(sei)
    sei.fMask = SEE_MASK_NOCLOSEPROCESS
    sei.lpVerb = "runas"
    sei.lpFile = exe
    sei.lpParameters = args
    sei.nShow = SW_SHOWNORMAL
    if not ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, args, None, SW_SHOWNORMAL):
        return None
    if not wait:
        return 0
    k32 = ctypes.windll.kernel32
    h = sei.hProcess
    if not h:
        return 0
    k32.WaitForSingleObject(h, 600000)
    code = ctypes.c_ulong()
    k32.GetExitCodeProcess(h, ctypes.byref(code))
    k32.CloseHandle(h)
    return code.value


def ensure_bandizip():
    """没装就先用包里自带的官方安装包装上（会弹 UAC）"""
    import patch as P
    exe = P.find_exe()
    if exe:
        return exe
    setup = None
    for name in ("BANDIZIP-SETUP-BETA.EXE", "BANDIZIP-SETUP.EXE"):
        for base in (PKG, APP):
            p = os.path.join(base, name)
            if os.path.exists(p):
                setup = p
                break
        if setup:
            break
    if not setup:
        return None
    say("      没装 Bandizip，开始用包内安装包安装（会弹 UAC，请点“是”）...")
    run_elevated(setup, "/auto")
    import time
    for _ in range(40):
        time.sleep(3)
        exe = P.find_exe()
        if exe:
            return exe
    return P.find_exe()


def kill_old_guard():
    """干掉旧的守护/启动器进程，避免两份抢着干"""
    sys.path.insert(0, APP)
    try:
        import patch as P
    except Exception:
        return
    me = os.getpid()
    for pid in P.find_pids("pythonw.exe") + P.find_pids("python.exe"):
        if pid == me:
            continue
        cl = P.cmdline_of(pid)
        if cl and ("patch.py" in cl or "bandizippro" in cl.lower()):
            h = P._open(pid)
            if h:
                P.k32.TerminateProcess(h, 0)
                P.k32.CloseHandle(h)


def write_cmd(path, lines):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="gbk", errors="ignore", newline="\r\n") as f:
        f.write("@echo off\r\n")
        for ln in lines:
            f.write(ln + "\r\n")


def main():
    say("=" * 56)
    say(" Bandizip Pro 安装程序")
    say("=" * 56)

    # 1. 先看看有没有装 Bandizip（没有就用包内安装包装）
    sys.path.insert(0, APP)
    import patch as P
    exe = P.find_exe()
    if not exe:
        exe = ensure_bandizip()
    if exe:
        say("[1/4] 找到 Bandizip: %s" % exe)
    else:
        say("[1/4] 没找到 Bandizip，也没装成功。请手动安装：")
        say("      https://www.bandisoft.com/bandizip/")
        say("      装完再运行一次本安装程序。")

    # 2. 复制文件
    say("[2/4] 安装到 %s" % DST)
    kill_old_guard()
    time.sleep(0.4)
    if os.path.exists(DST):
        shutil.rmtree(DST, ignore_errors=True)
    shutil.copytree(APP, os.path.join(DST, "app"))

    # 3. 快捷入口
    write_cmd(os.path.join(DST, "启动 Bandizip Pro.cmd"),
              ['start "" "%s" "%s"' % (PYW, PATCH)])
    write_cmd(DESKTOP_CMD, ['start "" "%s" "%s"' % (PYW, PATCH)])
    write_cmd(STARTUP_CMD, ['start "" "%s" "%s" --guard' % (PYW, PATCH)])
    say("[3/4] 已创建：桌面「Bandizip Pro」+ 开机守护")

    # 4. 自检
    if exe:
        say("[4/4] 自检：")
        r = subprocess.run([os.path.join(DST, "app", "python", "python.exe"),
                            os.path.join(DST, "app", "patch.py"), "--check"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        for line in (r.stdout or "").splitlines()[:2]:
            say("      " + line)
    else:
        say("[4/4] 跳过自检（没有 Bandizip）")

    say("")
    say("装好了。双击桌面「Bandizip Pro」即可，打开就是 Professional。")
    say("卸载：运行 %s\\卸载.cmd" % PKG)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print("安装失败:", e)
        input("按回车退出...")
        sys.exit(1)
