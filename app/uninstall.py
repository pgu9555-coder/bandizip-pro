#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Bandizip Pro 卸载"""
import os, sys, shutil

APP = os.path.dirname(os.path.abspath(__file__))
DST = os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "BandizipPro")
DESKTOP = os.path.join(os.path.expanduser("~"), "Desktop")
STARTUP = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup")


def main():
    print("正在卸载 Bandizip Pro ...")
    # 先杀守护
    try:
        sys.path.insert(0, APP)
        import patch as P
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
    except Exception:
        pass

    for f in (os.path.join(DESKTOP, "Bandizip Pro.cmd"),
              os.path.join(STARTUP, "BandizipProGuard.cmd")):
        try:
            if os.path.exists(f):
                os.remove(f)
                print("  删除", f)
        except OSError as e:
            print("  删不掉", f, e)

    # 自己不在 DST 里才删 DST，否则删不掉自己
    inside = os.path.normcase(os.path.abspath(APP)).startswith(os.path.normcase(DST))
    if inside:
        # 从安装目录里跑的：交棒给一个临时批处理，等本进程退出后再删
        import tempfile, subprocess
        tmp = os.path.join(tempfile.gettempdir(), "bdzpro_uninstall_%d.cmd" % os.getpid())
        with open(tmp, "w", encoding="gbk", errors="ignore", newline="\r\n") as f:
            f.write("@echo off\r\n")
            f.write("timeout /t 2 >nul\r\n")
            f.write('rmdir /s /q "%s"\r\n' % DST)
            f.write('del "%%~f0"\r\n')
        subprocess.Popen(["cmd", "/c", tmp], creationflags=0x08000000, close_fds=True)
        print("  安装目录将在本窗口关闭后删除：%s" % DST)
    else:
        shutil.rmtree(DST, ignore_errors=True)
        print("  删除", DST)

    print("卸载完成。Bandizip 本体没动，还是原版。")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print("卸载出错:", e)
        sys.exit(1)
