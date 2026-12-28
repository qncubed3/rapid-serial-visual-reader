@echo off
rem Builds bin\rsvp-quick.exe with the C# compiler that ships with Windows (.NET Framework 4).
rem The launcher only forwards to rsvp.py, so it rarely needs rebuilding. Each rebuild produces
rem a new file that antivirus scans again on first launch, so an existing exe is kept unless
rem you run:  build-launcher.cmd force
set "OUT=%~dp0..\bin\rsvp-quick.exe"
if exist "%OUT%" if /i not "%~1"=="force" (
  echo bin\rsvp-quick.exe already exists; keeping it. Use "build-launcher.cmd force" to rebuild.
  exit /b 0
)
"%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /optimize ^
  /reference:System.Windows.Forms.dll /out:"%OUT%" "%~dp0rsvp-quick.cs"
