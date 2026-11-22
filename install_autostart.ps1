# Start JARVIS (hidden) every time you log in to Windows, so "Hello Jarvis" always works.
# Adds one shortcut to your Startup folder. Undo with uninstall_autostart.ps1.

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonw = Join-Path $here ".venv\Scripts\pythonw.exe"
$startup = [Environment]::GetFolderPath("Startup")
$link = Join-Path $startup "Jarvis.lnk"

$shell = New-Object -ComObject WScript.Shell
$sc = $shell.CreateShortcut($link)
$sc.TargetPath = $pythonw
$sc.Arguments = "`"$(Join-Path $here 'launcher.py')`""
$sc.WorkingDirectory = $here
$sc.WindowStyle = 7  # minimized; pythonw shows no window anyway
$sc.Description = "JARVIS - say 'Hello Jarvis'"
$sc.Save()

Write-Output "Added: $link"
Write-Output "JARVIS will start in the background each time you log in."
