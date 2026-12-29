@echo off
setlocal
rem ============================================================
rem  deploy.cmd - mirror this folder into Wallpaper Engine's
rem  projects\myprojects\mistfield
rem  Auto-detects Steam path via registry; override with WE_PROJECTS.
rem ============================================================

if not defined WE_PROJECTS (
  for /f "tokens=2,*" %%A in ('reg query "HKCU\Software\Valve\Steam" /v SteamPath 2^>nul ^| findstr /i "SteamPath"') do (
    set "STEAM_DIR=%%B"
  )
)
if not defined WE_PROJECTS if not defined STEAM_DIR (
  for /f "tokens=2,*" %%A in ('reg query "HKLM\SOFTWARE\WOW6432Node\Valve\Steam" /v InstallPath 2^>nul ^| findstr /i "InstallPath"') do (
    set "STEAM_DIR=%%B"
  )
)
if not defined WE_PROJECTS if defined STEAM_DIR set "STEAM_DIR=%STEAM_DIR:/=\%"
if not defined WE_PROJECTS if defined STEAM_DIR (
  if exist "%STEAM_DIR%\steamapps\common\wallpaper_engine\projects\myprojects\" (
    set "WE_PROJECTS=%STEAM_DIR%\steamapps\common\wallpaper_engine\projects\myprojects"
  )
)
if not defined WE_PROJECTS (
  set "WE_PROJECTS=D:\Download\steamapps\common\wallpaper_engine\projects\myprojects"
)

set "DST=%WE_PROJECTS%\mistfield"
set "SRC=%~dp0"
if "%SRC:~-1%"=="\" set "SRC=%SRC:~0,-1%"

if not exist "%WE_PROJECTS%\" (
  echo [ERROR] Wallpaper Engine myprojects folder not found:
  echo         %WE_PROJECTS%
  echo         Set WE_PROJECTS environment variable or install Wallpaper Engine.
  exit /b 1
)

robocopy "%SRC%" "%DST%" /MIR /XF deploy.cmd /NJH /NJS /NDL /NP >nul
if errorlevel 8 (
  echo [ERROR] robocopy failed.
  exit /b 1
)

echo [OK] Synced to %DST%
echo Re-select this wallpaper in Wallpaper Engine (or restart WE) to apply.
exit /b 0
