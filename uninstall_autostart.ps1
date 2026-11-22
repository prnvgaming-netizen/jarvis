# Stop JARVIS starting at login (removes the Startup shortcut added by install_autostart.ps1).

$link = Join-Path ([Environment]::GetFolderPath("Startup")) "Jarvis.lnk"
if (Test-Path $link) {
    Remove-Item $link
    Write-Output "Removed: $link"
} else {
    Write-Output "JARVIS was not set to start at login."
}
