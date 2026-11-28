"""Always-open PowerShell for JARVIS.

On this PC a fresh powershell.exe takes 8-20 seconds to start (the antivirus inspects every launch), so instead of
starting one per command JARVIS keeps a couple of PowerShell hosts running in the background and hands them commands.
A command then costs milliseconds, not seconds.

    import fastshell
    fastshell.warm()                              # at startup (starts the hosts in the background)
    out, ok = fastshell.run("Get-PSDrive C")      # thread-safe; falls back to a normal launch if anything goes wrong
"""

from __future__ import annotations

import base64
import os
import queue
import subprocess
import threading
import time
import uuid

EXE = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
HOSTS = 2           # two, so a slow command never makes the next one wait
MAX_OUT = 20000

# Runs inside each host once: UTF-8 output, no progress bars, and a loop that reads one base64 command per line.
_BOOT = r"""
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$OutputEncoding = [Text.Encoding]::UTF8
$__home = (Get-Location).Path
$__sys = "$env:SystemRoot\System32;$env:SystemRoot;$env:SystemRoot\System32\Wbem;$env:SystemRoot\System32\WindowsPowerShell\v1.0"
if ($env:Path -notlike "*$env:SystemRoot\System32;*") { $env:Path = "$__sys;$env:Path" }
while ($true) {
  $__line = [Console]::In.ReadLine()
  if ($__line -eq $null) { break }
  $__parts = $__line.Split(' ')
  $__tag = $__parts[0]
  $__cwd = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($__parts[1]))
  $__cmd = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($__parts[2]))
  $__ok = $true
  try {
    if ($__cwd) { Set-Location -LiteralPath $__cwd } else { Set-Location -LiteralPath $__home }
    $global:LASTEXITCODE = 0
    $__out = & ([ScriptBlock]::Create($__cmd)) 2>&1 | Out-String -Width 220
    if ($LASTEXITCODE -ne 0) { $__ok = $false }
  } catch {
    $__out = "ERROR: " + $_.Exception.Message
    $__ok = $false
  }
  [Console]::Out.Write($__out)
  [Console]::Out.WriteLine("")
  [Console]::Out.WriteLine("<<<" + $__tag + "|" + $__ok + ">>>")
  [Console]::Out.Flush()
}
"""


class _Host:
    def __init__(self):
        self.lock = threading.Lock()
        self.proc: subprocess.Popen | None = None
        self.lines: queue.Queue = queue.Queue()
        self.ready = threading.Event()

    def start(self):
        enc = base64.b64encode(_BOOT.encode("utf-16-le")).decode()
        self.lines = queue.Queue()
        self.proc = subprocess.Popen([EXE, "-NoProfile", "-NoLogo", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                      "-EncodedCommand", enc],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     creationflags=NO_WINDOW)
        q, out = self.lines, self.proc.stdout
        threading.Thread(target=lambda: [q.put(l) for l in iter(out.readline, b"")] + [q.put(None)], daemon=True).start()
        self.ready.set()

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def kill(self):
        try:
            if self.proc:
                self.proc.kill()
        except Exception:
            pass
        self.proc = None
        self.ready.clear()

    def run(self, command: str, cwd: str | None, timeout: float) -> tuple[str, bool]:
        if not self.alive():
            self.start()
        tag = uuid.uuid4().hex[:12]
        b = lambda s: base64.b64encode((s or "").encode("utf-8")).decode()  # noqa: E731
        self.proc.stdin.write(f"{tag} {b(cwd)} {b(command)}\n".encode())  # an empty cwd = JARVIS's own folder
        self.proc.stdin.flush()
        end, got, marker = time.time() + timeout, [], f"<<<{tag}|".encode()
        while True:
            left = end - time.time()
            if left <= 0:
                self.kill()  # a stuck command: throw this host away, a fresh one starts next time
                return "".join(x.decode("utf-8", "replace") for x in got)[-MAX_OUT:] + \
                    f"\n(stopped after {int(timeout)} seconds)", False
            try:
                line = self.lines.get(timeout=min(left, 1.0))
            except queue.Empty:
                continue
            if line is None:
                self.kill()
                return "".join(x.decode("utf-8", "replace") for x in got)[-MAX_OUT:] or "PowerShell closed.", False
            if line.startswith(marker):
                ok = b"|True>>>" in line
                text = b"".join(got).decode("utf-8", "replace").strip()
                return text[-MAX_OUT:], ok
            got.append(line)


_hosts = [_Host() for _ in range(HOSTS)]
_pick = threading.Lock()


def warm():
    """Start the hosts in the background (each takes a while on this PC; afterwards every command is instant)."""
    if os.name != "nt":  # no Windows PowerShell (e.g. inside the Linux Docker image)
        return
    def go(h):
        with h.lock:
            if not h.alive():
                h.start()
                # wait until it has really booted, and load the modules most commands use: the first CIM / WMI
                # query in a fresh PowerShell otherwise costs ~20 s on this PC
                h.run("Import-Module CimCmdlets, Microsoft.PowerShell.Management, Microsoft.PowerShell.Utility; "
                      "Get-CimInstance Win32_Battery | Out-Null; Get-CimInstance Win32_OperatingSystem | Out-Null", None, 180)
    for h in _hosts:
        threading.Thread(target=go, args=(h,), daemon=True).start()


def run(command: str, cwd: str | None = None, timeout: float = 90) -> tuple[str, bool]:
    """Run a PowerShell command. Returns (output, ok). Thread-safe."""
    # take a free, already-running host if there is one
    host = None
    with _pick:
        for h in sorted(_hosts, key=lambda h: not h.alive()):
            if h.lock.acquire(blocking=False):
                host = h
                break
    if host is None:  # all busy: wait for the first
        host = _hosts[0]
        host.lock.acquire()
    try:
        try:
            return host.run(command, cwd, timeout)
        except Exception as exc:  # broken pipe etc.: start over once
            host.kill()
            try:
                return host.run(command, cwd, timeout)
            except Exception:
                return f"ERROR: {exc}", False
    finally:
        host.lock.release()


async def arun(command: str, cwd: str | None = None, timeout: float = 90) -> tuple[str, bool]:
    import asyncio
    return await asyncio.to_thread(run, command, cwd, timeout)


if __name__ == "__main__":
    t = time.time(); warm()
    print(run("Get-PSDrive C | % { '{0:N1} GB free' -f ($_.Free/1GB) }"), round(time.time() - t, 2), "s (first, includes start)")
    for c in ("1+1", "Get-Date -Format HH:mm:ss", "'naïve ✓ utf8'", "Get-Item nope", "cmd /c exit 3", "Get-Location", "$x = 5", "$x"):
        t = time.time(); print(repr(run(c)), round(time.time() - t, 3), "s")
