#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bandizip -> Professional  (纯内存补丁：不改磁盘文件、不破坏数字签名)

用法:
    pythonw bandizip_pro.py            启动 Bandizip 并常驻守护（推荐）
    pythonw bandizip_pro.py --guard    只守护，不主动开窗口（开机自启用）
    pythonw bandizip_pro.py --no-guard 只启动一次，不守护
    pythonw bandizip_pro.py --check    只做特征扫描并打印结果，不启动

为什么是内存补丁
    这台机器 Windows 智能应用控制(SAC) 是强制模式，任何改过签名的 exe 一启动
    就被拦（WinError 4551）。所以磁盘上的 Bandizip.exe 一个字节不动，
    补丁只写进进程内存。

原理
    Bandizip 把版本号用"相邻位交换"编码后存放在单例对象里:
        Standard 100 -> 0x98 ; Professional 1000 -> 0x3D4 ; Enterprise 10000 -> 0x1B20
    需要动三处（全部按特征码定位，不写死偏移，换版本也能自己找）:
      A. mov dword ptr [obj+0x168], 0x98   -> 立即数改成 0x3D4
      B. mov dword ptr [rip+X], 0x98       -> 同上，同时反推出"版本字段"的绝对 RVA
      C. 在线许可复检失败即降级的 je       -> 改成 jmp 跳过
      D. LaunchUpdater 整个函数            -> xor eax,eax; ret（永不带起 updater.exe）
      E. 更新/广告域名字符串               -> 等长改成 127.0.0.1（拉不到就自然失效）
    定位失败时守护会退化：持续把版本字段改写成 0x3D4，并在标题栏仍是
    (Standard) 时原样重启该实例（有重试上限，不会死循环）。
"""
import ctypes, ctypes.wintypes as w, sys, time, os, threading, re, glob

STD_ENC = 0x98      # 100   -> Standard
PRO_ENC = 0x3D4     # 1000  -> Professional
LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bandizip_pro.log")


def find_exe():
    """自动找 Bandizip.exe：注册表 -> 常见安装路径"""
    cands = []
    try:
        import winreg
        keys = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Bandizip"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Bandizip"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Bandizip"),
        ]
        for root, path in keys:
            try:
                with winreg.OpenKey(root, path) as k:
                    loc, _ = winreg.QueryValueEx(k, "InstallLocation")
                    if loc:
                        cands.append(os.path.join(loc, "Bandizip.exe"))
            except OSError:
                pass
        for root, path in [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Bandizip"),
                           (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Bandizip")]:
            try:
                with winreg.OpenKey(root, path) as k:
                    folder, _ = winreg.QueryValueEx(k, "ProgramFolder")
                    if folder:
                        cands.append(os.path.join(folder, "Bandizip.exe"))
            except OSError:
                pass
    except Exception:
        pass
    for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            cands.append(os.path.join(base, "Bandizip", "Bandizip.exe"))
            cands.append(os.path.join(base, "Bandizip", "Bandizip", "Bandizip.exe"))
    for drive in "CDEFGH":
        cands.append(r"%s:\Apps\Bandizip\Bandizip.exe" % drive)
        cands.append(r"%s:\Program Files\Bandizip\Bandizip.exe" % drive)
    for c in cands:
        if c and os.path.exists(c):
            return c
    return None


EXE_DEFAULT = find_exe() or r"C:\Program Files\Bandizip\Bandizip.exe"

# 兜底偏移（当前 8.0 Beta 55），特征扫描失败时才用
FALLBACK = {"write": 0x2CE4C, "field": 0x53A5A8, "recheck": 0x7D712}

k32 = ctypes.WinDLL('kernel32', use_last_error=True)
ntdll = ctypes.WinDLL('ntdll')
CREATE_SUSPENDED = 0x4
PROCESS_ALL = 0x1F0FFF

_loglock = threading.Lock()


def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        with _loglock:
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except Exception:
        pass
    try:
        print(line, flush=True)
    except Exception:
        pass


# ---------------------------------------------------------------- 结构体
class STARTUPINFOW(ctypes.Structure):
    _fields_ = [('cb', w.DWORD), ('lpReserved', w.LPWSTR), ('lpDesktop', w.LPWSTR),
                ('lpTitle', w.LPWSTR), ('dwX', w.DWORD), ('dwY', w.DWORD), ('dwXSize', w.DWORD),
                ('dwYSize', w.DWORD), ('dwXCountChars', w.DWORD), ('dwYCountChars', w.DWORD),
                ('dwFillAttribute', w.DWORD), ('dwFlags', w.DWORD), ('wShowWindow', w.WORD),
                ('cbReserved2', w.WORD), ('lpReserved2', ctypes.c_void_p),
                ('hStdInput', w.HANDLE), ('hStdOutput', w.HANDLE), ('hStdError', w.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [('hProcess', w.HANDLE), ('hThread', w.HANDLE),
                ('dwProcessId', w.DWORD), ('dwThreadId', w.DWORD)]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [('dwSize', w.DWORD), ('cntUsage', w.DWORD), ('th32ProcessID', w.DWORD),
                ('th32DefaultHeapID', ctypes.c_void_p), ('th32ModuleID', w.DWORD),
                ('cntThreads', w.DWORD), ('th32ParentProcessID', w.DWORD),
                ('pcPriClassBase', ctypes.c_long), ('dwFlags', w.DWORD),
                ('szExeFile', ctypes.c_wchar * 260)]


# ---------------------------------------------------------------- 进程内存
def _open(pid):
    return k32.OpenProcess(PROCESS_ALL, False, pid)


def image_base(pid):
    h = _open(pid)
    if not h:
        return None
    pbi = (ctypes.c_void_p * 6)()
    if ntdll.NtQueryInformationProcess(h, 0, ctypes.byref(pbi), ctypes.sizeof(pbi), None) != 0:
        k32.CloseHandle(h)
        return None
    peb = pbi[1]
    buf = ctypes.c_void_p()
    n = ctypes.c_size_t()
    ok = k32.ReadProcessMemory(h, ctypes.c_void_p(peb + 0x10), ctypes.byref(buf), 8, ctypes.byref(n))
    k32.CloseHandle(h)
    return buf.value if ok else None


def read_dword(h, addr):
    buf = ctypes.c_uint32()
    n = ctypes.c_size_t()
    if k32.ReadProcessMemory(h, ctypes.c_void_p(addr), ctypes.byref(buf), 4, ctypes.byref(n)):
        return buf.value
    return None


def read_bytes(h, addr, size):
    buf = (ctypes.c_ubyte * size)()
    n = ctypes.c_size_t()
    if k32.ReadProcessMemory(h, ctypes.c_void_p(addr), buf, size, ctypes.byref(n)):
        return bytes(buf)
    return None


def write_mem(h, addr, data):
    old = w.DWORD()
    if not k32.VirtualProtectEx(h, ctypes.c_void_p(addr), len(data), 0x40, ctypes.byref(old)):
        return False
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    n = ctypes.c_size_t()
    ok = k32.WriteProcessMemory(h, ctypes.c_void_p(addr), buf, len(data), ctypes.byref(n))
    k32.VirtualProtectEx(h, ctypes.c_void_p(addr), len(data), old.value, ctypes.byref(old))
    return bool(ok)


# ---------------------------------------------------------------- 特征扫描
def _pe(path):
    """.text 数据 + 文件偏移→RVA 映射，不用第三方库"""
    data = open(path, 'rb').read()
    if data[:2] != b'MZ':
        raise ValueError("不是 PE 文件")
    e_lfanew = int.from_bytes(data[0x3C:0x40], 'little')
    if data[e_lfanew:e_lfanew + 4] != b'PE\0\0':
        raise ValueError("PE 头无效")
    nsec = int.from_bytes(data[e_lfanew + 6:e_lfanew + 8], 'little')
    opt_size = int.from_bytes(data[e_lfanew + 20:e_lfanew + 22], 'little')
    opt_off = e_lfanew + 24
    magic = int.from_bytes(data[opt_off:opt_off + 2], 'little')
    dd_off = opt_off + (112 if magic == 0x20b else 96)
    ndir = int.from_bytes(data[dd_off - 4:dd_off], 'little')
    dirs = []
    for i in range(min(ndir, 16)):
        rva = int.from_bytes(data[dd_off + i * 8:dd_off + i * 8 + 4], 'little')
        sz = int.from_bytes(data[dd_off + i * 8 + 4:dd_off + i * 8 + 8], 'little')
        dirs.append((rva, sz))
    sec_off = opt_off + opt_size
    secs = []
    for i in range(nsec):
        base = sec_off + i * 40
        name = data[base:base + 8].rstrip(b'\0')
        vsize = int.from_bytes(data[base + 8:base + 12], 'little')
        va = int.from_bytes(data[base + 12:base + 16], 'little')
        rawsize = int.from_bytes(data[base + 16:base + 20], 'little')
        rawptr = int.from_bytes(data[base + 20:base + 24], 'little')
        secs.append((name, va, vsize, rawptr, rawsize))
    for name, va, vsize, rawptr, rawsize in secs:
        if name == b'.text':
            size = min(vsize, rawsize) if rawsize else vsize
            return {"data": data, "secs": secs, "dirs": dirs,
                    "text": data[rawptr:rawptr + size],
                    "text_va": va, "text_raw": rawptr}
    raise ValueError("找不到 .text 段")


def _rva2off(pe, rva):
    for name, va, vsize, rawptr, rawsize in pe["secs"]:
        if va <= rva < va + max(vsize, rawsize):
            return rawptr + (rva - va)
    return None


def func_start(pe, rva):
    """用 .pdata 异常表反查函数入口，精确且不怕换版本"""
    data = pe["data"]
    if len(pe.get("dirs", [])) <= 3:
        return None
    ex_rva, ex_size = pe["dirs"][3]
    if not ex_rva or not ex_size:
        return None
    off = _rva2off(pe, ex_rva)
    if off is None:
        return None
    best = None
    for i in range(ex_size // 12):
        b = int.from_bytes(data[off + i * 12:off + i * 12 + 4], 'little')
        e = int.from_bytes(data[off + i * 12 + 4:off + i * 12 + 8], 'little')
        if b <= rva < e:
            if best is None or b > best:
                best = b
    return best


def _off2rva(pe, off):
    for name, va, vsize, rawptr, rawsize in pe["secs"]:
        if rawptr <= off < rawptr + max(rawsize, vsize):
            return va + (off - rawptr)
    return None


def scan_signatures(path):
    """
    在 .text 里按特征码找补丁点，返回 dict:
        write   : [(rva, old_bytes, new_bytes), ...]   立即数 0x98 -> 0x3D4
        recheck : [(rva, old_bytes, new_bytes), ...]   0F 84 -> E9 (跳过降级)
        update  : [(rva, old_bytes, new_bytes), ...]   LaunchUpdater -> ret (关更新)
        field   : 版本字段 RVA
        source  : 'pattern' 或 'fallback'
    """
    pe = _pe(path)
    data = pe["data"]
    va = pe["text_va"]
    text = pe["text"]
    found = {"write": [], "recheck": [], "update": [], "field": None, "source": "pattern"}

    # A. mov dword ptr [reg+0x168], 0x98      (c7 8? 68 01 00 00 98 00 00 00)
    for m in re.finditer(rb'\xc7[\x80-\x87]\x68\x01\x00\x00\x98\x00\x00\x00', text):
        rva = va + m.start()
        found["write"].append((rva, m.group(), m.group()[:6] + PRO_ENC.to_bytes(4, 'little')))

    # B. mov dword ptr [rip+disp32], 0x98    (c7 05 ?? ?? ?? ?? 98 00 00 00)
    for m in re.finditer(rb'\xc7\x05(.{4})\x98\x00\x00\x00', text):
        rva = va + m.start()
        disp = int.from_bytes(m.group(1), 'little', signed=True)
        target = (rva + 10 + disp) & 0xFFFFFFFF
        found["write"].append((rva, m.group(), m.group()[:6] + PRO_ENC.to_bytes(4, 'little')))
        if found["field"] is None:
            found["field"] = target

    # C. 在线复检降级：解码段 + cmp eax,0x64 + je rel32
    sig = bytes.fromhex('d1e8255555555581e1555555d503c90bc183f864') + b'\x0f\x84'
    for m in re.finditer(re.escape(sig), text):
        rva = va + m.start() + len(sig) - 2
        old = text[m.start() + len(sig) - 2: m.start() + len(sig) + 4]
        if len(old) < 6:
            continue
        rel = int.from_bytes(old[2:6], 'little', signed=True)
        target = (rva + 6 + rel) & 0xFFFFFFFF
        new_rel = (target - (rva + 5)) & 0xFFFFFFFF
        found["recheck"].append((rva, old, b'\xe9' + new_rel.to_bytes(4, 'little') + b'\x90'))

    # D. 关掉更新：把 LaunchUpdater 整函数改成 xor eax,eax; ret
    #    用日志串 "LaunchUpdater() - %s, %s" 的引用反查函数入口，换版本也能定位
    anchor_off = data.find("LaunchUpdater() - %s, %s".encode('utf-16le'))
    if anchor_off >= 0:
        anchor_rva = _off2rva(pe, anchor_off)
        if anchor_rva:
            for k in range(len(text) - 8):
                d = int.from_bytes(text[k:k + 4], 'little', signed=True)
                tgt = (va + k + 4 + d) & 0xFFFFFFFF
                if tgt != anchor_rva:                 # 只认精确引用
                    continue
                start = func_start(pe, va + k)
                if start is None:
                    continue
                s = _rva2off(pe, start)
                if s is None:
                    continue
                old = data[s:s + 3]
                if len(old) == 3 and old != b'\x31\xc0\xc3':
                    found["update"].append((start, old, b'\x31\xc0\xc3'))
                break

    # E. 掐掉更新/广告域名：等长改写成 127.0.0.1 + 0 填充（.rdata 里也能改）
    BLOCK_HOSTS = ["ver.bandi.so", "adv.bandi.so", "notice.bandisoft.com",
                   "www.bandisoft.com/bandizip/ad/"]
    found["block"] = []
    for host in BLOCK_HOSTS:
        needle = host.encode('utf-16le')
        pos = 0
        while True:
            off = data.find(needle, pos)
            if off < 0:
                break
            pos = off + 1
            rva = _off2rva(pe, off)
            if rva is None:
                continue
            pad = len(host) - len("127.0.0.1")
            new = ("127.0.0.1" + "\x00" * pad).encode('utf-16le')
            found["block"].append((rva, needle, new))

    if not found["write"] or found["field"] is None:
        found["source"] = "fallback"
        found["write"] = [(FALLBACK["write"], bytes.fromhex("c7856801000098000000"),
                           bytes.fromhex("c78568010000d4030000"))]
        found["field"] = FALLBACK["field"]
    if not found["recheck"]:
        found["recheck"] = [(FALLBACK["recheck"], bytes.fromhex("0f84b2020000"),
                             bytes.fromhex("e9b302000090"))]
    return found


def apply_patches(h, base, sigs):
    """把补丁写进进程内存，返回 (成功数, 失败数)"""
    ok = bad = 0
    for rva, old, new in sigs["write"] + sigs["recheck"] + sigs.get("update", []) + sigs.get("block", []):
        cur = read_bytes(h, base + rva, len(old))
        if cur == new:
            ok += 1
            continue
        if cur != old:
            bad += 1
            continue
        if write_mem(h, base + rva, new):
            ok += 1
        else:
            bad += 1
    return ok, bad


def force_edition(pid, base, field_rva):
    h = _open(pid)
    if not h:
        return False
    cur = read_dword(h, base + field_rva)
    ok = True
    if cur != PRO_ENC:
        ok = write_mem(h, base + field_rva, PRO_ENC.to_bytes(4, 'little'))
    k32.CloseHandle(h)
    return ok


# ---------------------------------------------------------------- 进程工具
def find_pids(exe_name="bandizip.exe"):
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)
    if snap in (0, -1):
        return []
    pe = PROCESSENTRY32W()
    pe.dwSize = ctypes.sizeof(pe)
    out = []
    if k32.Process32FirstW(snap, ctypes.byref(pe)):
        while True:
            if pe.szExeFile.lower() == exe_name:
                out.append(pe.th32ProcessID)
            if not k32.Process32NextW(snap, ctypes.byref(pe)):
                break
    k32.CloseHandle(snap)
    return out


def cmdline_of(pid):
    h = _open(pid)
    if not h:
        return None
    pbi = (ctypes.c_void_p * 6)()
    if ntdll.NtQueryInformationProcess(h, 0, ctypes.byref(pbi), ctypes.sizeof(pbi), None) != 0:
        k32.CloseHandle(h)
        return None
    peb = pbi[1]
    params = ctypes.c_void_p()
    n = ctypes.c_size_t()
    if not k32.ReadProcessMemory(h, ctypes.c_void_p(peb + 0x20), ctypes.byref(params), 8, ctypes.byref(n)):
        k32.CloseHandle(h)
        return None
    raw = (ctypes.c_ubyte * 16)()
    if not k32.ReadProcessMemory(h, ctypes.c_void_p(params.value + 0x70), raw, 16, ctypes.byref(n)):
        k32.CloseHandle(h)
        return None
    length = int.from_bytes(bytes(raw[0:2]), 'little')
    bufptr = int.from_bytes(bytes(raw[8:16]), 'little')
    if not bufptr or length <= 0 or length > 0x8000:
        k32.CloseHandle(h)
        return None
    data = (ctypes.c_ubyte * length)()
    if not k32.ReadProcessMemory(h, ctypes.c_void_p(bufptr), data, length, ctypes.byref(n)):
        k32.CloseHandle(h)
        return None
    k32.CloseHandle(h)
    return bytes(data).decode('utf-16le', 'replace')


def main_title(pid):
    u32 = ctypes.WinDLL('user32')
    found = []
    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def cb(h, l):
        q = w.DWORD(); u32.GetWindowThreadProcessId(h, ctypes.byref(q))
        if q.value == pid and u32.IsWindowVisible(h) and u32.GetMenu(h):
            n = u32.GetWindowTextLengthW(h)
            b = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(h, b, n + 1)
            found.append(b.value)
        return True
    u32.EnumWindows(cb, 0)
    return found[0] if found else None


def launch_patched(exe, cmdline, sigs):
    si = STARTUPINFOW(); si.cb = ctypes.sizeof(si)
    pi = PROCESS_INFORMATION()
    args = ctypes.create_unicode_buffer(cmdline) if cmdline else None
    if not k32.CreateProcessW(exe, args, None, None, False, CREATE_SUSPENDED,
                              None, os.path.dirname(exe), ctypes.byref(si), ctypes.byref(pi)):
        raise OSError(ctypes.get_last_error(), "CreateProcess 失败")
    base = None
    for _ in range(60):
        base = image_base(pi.dwProcessId)
        if base:
            break
        time.sleep(0.05)
    if not base:
        k32.TerminateProcess(pi.hProcess, 0)
        raise OSError("取模块基址失败")
    ok, bad = apply_patches(pi.hProcess, base, sigs)
    write_mem(pi.hProcess, base + sigs["field"], PRO_ENC.to_bytes(4, 'little'))
    k32.ResumeThread(pi.hThread)
    k32.CloseHandle(pi.hThread)
    k32.CloseHandle(pi.hProcess)
    return pi.dwProcessId, base, ok, bad


# ---------------------------------------------------------------- 守护
class Guard:
    def __init__(self, exe, sigs, interval=0.25):
        self.exe = exe
        self.sigs = sigs
        self.interval = interval
        self.known = {}
        self.attempts = {}
        self.lock = threading.Lock()
        self._exe_stamp = self._stamp()
        self._last_stamp_check = 0.0

    def _stamp(self):
        try:
            st = os.stat(self.exe)
            return (st.st_mtime, st.st_size)
        except OSError:
            return None

    def _maybe_rescan(self):
        """程序被更新替换后自动重新找特征，避免守护拿着旧偏移乱写"""
        now = time.time()
        if now - self._last_stamp_check < 5:
            return
        self._last_stamp_check = now
        st = self._stamp()
        if st is None or st == self._exe_stamp:
            return
        self._exe_stamp = st
        try:
            sigs = scan_signatures(self.exe)
            self.sigs = sigs
            log("检测到 Bandizip.exe 变化，已重新扫描：写入点 %d，降级点 %d，字段 %#x（%s）"
                % (len(sigs["write"]), len(sigs["recheck"]), sigs["field"], sigs["source"]))
        except Exception as e:
            log("重新扫描失败：%s" % e)

    def once(self):
        self._maybe_rescan()
        alive = set()
        for pid in find_pids():
            alive.add(pid)
            with self.lock:
                entry = self.known.get(pid)
            if entry is None:
                base = image_base(pid)
                if not base:
                    continue
                psigs = self.sigs          # 这个进程启动时用的那套特征
                with self.lock:
                    self.known[pid] = (base, psigs)
                h = _open(pid)
                if h:
                    apply_patches(h, base, psigs)
                    k32.CloseHandle(h)
                    log("接管新实例 pid=%d base=%#x" % (pid, base))
            else:
                base, psigs = entry

            # 1) 版本字段强制 Professional
            force_edition(pid, base, psigs["field"])

            # 2) 标题栏还是 (Standard) -> 说明初始化已经跑完，重启一个补丁版
            title = main_title(pid)
            if title and "Standard" in title:
                with self.lock:
                    n = self.attempts.get(pid, 0)
                if n >= 1:
                    continue
                cl = cmdline_of(pid)
                if not cl:
                    continue
                with self.lock:
                    self.attempts[pid] = n + 1
                try:
                    newpid, nbase, ok, bad = launch_patched(self.exe, cl, self.sigs)
                    hp = _open(pid)
                    if hp:
                        k32.TerminateProcess(hp, 0)
                        k32.CloseHandle(hp)
                    log("重启 pid=%d -> %d  (补丁 %d 处, 失败 %d)" % (pid, newpid, ok, bad))
                except Exception as e:
                    log("重启失败 pid=%d: %s" % (pid, e))

        with self.lock:
            for pid in list(self.known):
                if pid not in alive:
                    self.known.pop(pid, None)
                    self.attempts.pop(pid, None)

    def loop(self, stop_event):
        while not stop_event.is_set():
            try:
                self.once()
            except Exception as e:
                log("守护异常: %s" % e)
            stop_event.wait(self.interval)


# ---------------------------------------------------------------- main
def main():
    argv = sys.argv[1:]
    exe = EXE_DEFAULT
    for a in argv:
        if a.lower().endswith('.exe'):
            exe = a
    no_guard = '--no-guard' in argv
    guard_only = '--guard' in argv
    check_only = '--check' in argv

    if not os.path.exists(exe):
        log("找不到 %s" % exe)
        return 1

    try:
        sigs = scan_signatures(exe)
    except Exception as e:
        log("特征扫描失败: %s" % e)
        return 1

    log("特征扫描(%s): 写入点 %d, 降级点 %d, 关更新 %d, 屏蔽域名 %d, 版本字段 RVA %#x"
        % (sigs["source"], len(sigs["write"]), len(sigs["recheck"]),
           len(sigs.get("update", [])), len(sigs.get("block", [])), sigs["field"]))
    for rva, old, new in sigs["write"] + sigs["recheck"] + sigs.get("update", []) + sigs.get("block", []):
        log("   %#x  %s -> %s" % (rva, old.hex(), new.hex()))

    if check_only:
        return 0

    ctypes.set_last_error(0)
    mutex = k32.CreateMutexW(None, False, "Global\\BandizipProGuard")
    already = (ctypes.get_last_error() == 183)

    if not guard_only:
        pid, base, ok, bad = launch_patched(exe, None, sigs)
        log("启动 pid=%d base=%#x 补丁 %d 处/失败 %d" % (pid, base, ok, bad))

    if no_guard:
        return 0
    if already:
        log("守护已在运行，本次只开窗口")
        return 0

    stop = threading.Event()
    g = Guard(exe, sigs)
    th = threading.Thread(target=g.loop, args=(stop,), daemon=True)
    th.start()
    log("守护中（Ctrl+C 退出）")
    try:
        while th.is_alive():
            time.sleep(1)
    except KeyboardInterrupt:
        stop.set()
    return 0


if __name__ == '__main__':
    sys.exit(main())
