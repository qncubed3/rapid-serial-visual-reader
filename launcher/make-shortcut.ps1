# Creates bin\rsvp-quick.lnk: a shortcut that runs the signed pythonw.exe with "rsvp.py play --clip".
# It does the same as rsvp-quick.exe without a separate exe, so antivirus has no new program to scan.
# Usage: powershell -ExecutionPolicy Bypass -File launcher\make-shortcut.ps1
$root = Split-Path -Parent $PSScriptRoot
$pythonw = (Get-Command pythonw.exe -ErrorAction Stop).Source
$lnk = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $root "bin\rsvp-quick.lnk"))
$lnk.TargetPath = $pythonw
$lnk.Arguments = "`"$(Join-Path $root 'rsvp.py')`" play --clip"
$lnk.WorkingDirectory = $root
$lnk.Description = "Speed-read the clipboard with rsvp"
$lnk.Save()
Write-Output "Created $($lnk.FullName) -> $pythonw $($lnk.Arguments)"
