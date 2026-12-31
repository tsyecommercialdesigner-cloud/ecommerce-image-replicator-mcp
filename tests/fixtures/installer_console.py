"""Feed only the isolated Inno child whose command line names this test's launcher."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pywintypes
import win32console as console
import win32file
from win32com.client import GetObject

exe = sys.argv[1]
answers = json.loads(sys.stdin.read())
assert Path(exe).resolve().is_relative_to(Path.cwd().resolve())
wmi = GetObject("winmgmts:")
with subprocess.Popen([exe, "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"]) as entry:
    for _ in range(120):
        if entry.poll() is not None:
            raise RuntimeError(f"Entry exited early: {entry.returncode}")
        matches = [
            p.ProcessId
            for p in wmi.ExecQuery(
                "SELECT ProcessId, CommandLine FROM Win32_Process WHERE Name='python.exe'"
            )
            if f'--launcher "{exe}"' in (p.CommandLine or "")
        ]
        if matches:
            break
        time.sleep(0.25)
    (pid,) = matches
    try:
        console.FreeConsole()
    except pywintypes.error as exc:
        if exc.winerror != 6:  # CI may start without a console.
            raise
    for attempt in range(50):
        try:
            console.AttachConsole(pid)
            break
        except pywintypes.error as exc:
            if exc.winerror != 6 or attempt == 49:
                raise
            time.sleep(0.1)
    assert set(console.GetConsoleProcessList()) == {pid, os.getpid()}
    handle = win32file.CreateFile("CONIN$", 0xC0000000, 3, None, 3, 0, None)
    stream = console.PyConsoleScreenBufferType(handle.Detach())
    events = []
    for char in "\r".join([*answers, "", ""]):
        event = console.PyINPUT_RECORDType(1)
        event.Char = char
        event.KeyDown = True
        event.RepeatCount = 1
        event.VirtualKeyCode = 13 if char == "\r" else 0
        events.append(event)
    stream.WriteConsoleInput(events)
    console.FreeConsole()
    sys.exit(entry.wait(timeout=300))
