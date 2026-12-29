"""Git Bash の PID から、Windows 側のプロセスを挟んだ子孫も含めて一覧にする。

使い方: ps -el | python3 process_tree.py <PID>
1 行目に Git Bash の PID、2 行目に Git Bash の PID を持たない子孫の Windows の PID を出力する。
"""
import ctypes
from ctypes import wintypes
import re
import sys


class ProcessEntry(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * wintypes.MAX_PATH)]


def windows_processes():
    """(PID, 親 PID, 開始時刻) の一覧。Win32_Process は権限の絞られた環境で拒否されるので、スナップショットを使う。"""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.Process32FirstW.argtypes = kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if snapshot == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    rows, entry = [], ProcessEntry(dwSize=ctypes.sizeof(ProcessEntry))
    more = kernel32.Process32FirstW(snapshot, entry)
    while more:
        process = kernel32.OpenProcess(0x1000, False, entry.th32ProcessID)  # PROCESS_QUERY_LIMITED_INFORMATION
        if process:
            times = [wintypes.FILETIME() for _ in range(4)]
            if kernel32.GetProcessTimes(process, *times):
                rows.append((entry.th32ProcessID, entry.th32ParentProcessID,
                             times[0].dwHighDateTime << 32 | times[0].dwLowDateTime))
            kernel32.CloseHandle(process)
        more = kernel32.Process32NextW(snapshot, entry)
    kernel32.CloseHandle(snapshot)
    return rows


def descendants(root, shell_rows, windows_rows):
    """shell_rows は (PID, 親 PID, Windows の PID)、windows_rows は (PID, 親 PID, 開始時刻)。"""
    shell = {winpid: pid for pid, _, winpid in shell_rows}
    winpids = {pid: winpid for pid, _, winpid in shell_rows}
    started = {pid: ticks for pid, _, ticks in windows_rows}
    children = {}
    for pid, parent, winpid in shell_rows:
        children.setdefault(winpids.get(parent), set()).add(winpid)
    for pid, parent, ticks in windows_rows:
        # 終了した親の PID は再利用されるので、子より後に始まったプロセスは親とみなさない。
        if started.get(parent, ticks + 1) <= ticks:
            children.setdefault(parent, set()).add(pid)
    found, pending = set(), [winpids[root]] if root in winpids else []
    while pending:
        winpid = pending.pop()
        if winpid not in found:
            found.add(winpid)
            pending.extend(children.get(winpid, ()))
    return sorted(shell[p] for p in found if p in shell), sorted(p for p in found if p not in shell)


def main():
    shell_rows = []
    for line in sys.stdin:
        if m := re.match(r"\D*(\d+)\s+(\d+)\s+\d+\s+(\d+)\s", line):
            shell_rows.append(tuple(map(int, m.groups())))
    for pids in descendants(int(sys.argv[1]), shell_rows, windows_processes()):
        print(*pids)


if __name__ == "__main__":
    main()
