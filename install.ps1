# Star Fox (SpaceAnimalsRecomp) installer for Windows (driven by NUP Studio)
param(
    [string]$Nup = "",
    [string]$Dir = "",
    [string]$ShortcutName = "Star Fox",
    [string]$IconPath = "",
    [string]$LauncherUiPath = "",
    [switch]$NoDesktopShortcut
)

$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"
try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
    $OutputEncoding = [System.Text.Encoding]::UTF8
} catch {}
function Say($msg) { Write-Host "[StarFox-Recomp] $msg" -ForegroundColor Cyan }

if (-not $Nup -or -not (Test-Path -LiteralPath $Nup)) {
    Say "error: missing .nup file or game folder: $Nup"
    exit 1
}
if (-not $Dir) {
    $Dir = Join-Path $env:LOCALAPPDATA "Switch2Recomp\Star Fox"
}
$Dir = [System.IO.Path]::GetFullPath($Dir)
New-Item -ItemType Directory -Force -Path $Dir | Out-Null
Say "installing into $Dir"

$source = $PSScriptRoot
$globalMsysInstaller = Join-Path $source "..\..\install_msys2.ps1"
$clang64Prefix = "C:\msys64\clang64"
$clang64Bin = Join-Path $clang64Prefix "bin"

if (-not (Test-Path -LiteralPath (Join-Path $clang64Bin "clang.exe")) -or
    -not (Test-Path -LiteralPath (Join-Path $clang64Bin "ninja.exe")) -or
    -not (Test-Path -LiteralPath (Join-Path $clang64Bin "python.exe")) -or
    -not (Test-Path -LiteralPath (Join-Path $clang64Prefix "include\SDL3\SDL.h")) -or
    -not (Test-Path -LiteralPath (Join-Path $clang64Prefix "include\vpx\vpx_decoder.h")) -or
    -not (Test-Path -LiteralPath (Join-Path $clang64Prefix "include\vma\vk_mem_alloc.h"))) {
    if (-not (Test-Path -LiteralPath $globalMsysInstaller)) {
        Say "error: MSYS2 missing and global installer not found: $globalMsysInstaller"
        exit 1
    }
    & $globalMsysInstaller -Msys "C:\msys64"
    if ($LASTEXITCODE -ne 0) {
        Say "MSYS2 installation cancelled or failed; stopping recompilation."
        exit 1
    }
}

$pyExe = Join-Path $clang64Bin "python.exe"
if (-not (Test-Path -LiteralPath $pyExe)) {
    Say "error: required Python interpreter missing: $pyExe"
    exit 1
}

$env:PATH = "$clang64Bin;" + $env:PATH
$env:PYTHONUTF8 = "1"
$env:PYTHONUNBUFFERED = "1"
$env:PYTHON_JIT = "0"

# Pin to E-cores on Intel 13th/14th-gen for heavy Python/C++ codegen stability
$proc = [System.Diagnostics.Process]::GetCurrentProcess()
$jobs = [Math]::Max(1, [Math]::Min([Environment]::ProcessorCount, 12))
try {
    $cpuName = (Get-CimInstance Win32_Processor | Select-Object -First 1 -ExpandProperty Name)
    if ($cpuName -match 'Intel.*1[34]\d{3}' -and [Environment]::ProcessorCount -gt 16) {
        $eCoreMask = [int64]0
        for ($c = 16; $c -lt [Math]::Min(63, [Environment]::ProcessorCount); $c++) {
            $eCoreMask = $eCoreMask -bor ([int64]1 -shl $c)
        }
        if ($eCoreMask -gt 0) {
            Say "detected ${cpuName}: pinning codegen & build to E-cores for stability"
            $proc.ProcessorAffinity = [IntPtr]$eCoreMask
            $jobs = [Math]::Max(1, [Math]::Min([Environment]::ProcessorCount - 16, 12))
        }
    }
} catch {}

# ---- Global Saves folder (<ParentDir>\Saves\<GameFolderName>) ----
$parentInstallDir = Split-Path -Parent $Dir
$globalSavesRoot = Join-Path $parentInstallDir "Saves"
$globalSaveDir = Join-Path $globalSavesRoot (Split-Path -Leaf $Dir)
New-Item -ItemType Directory -Force -Path $globalSaveDir | Out-Null

$legacySaveDirs = @(
    (Join-Path $Dir "save"),
    (Join-Path $env:APPDATA "SpaceAnimalsRecomp\save")
)
foreach ($legacyDir in $legacySaveDirs) {
    if ((Test-Path -LiteralPath $legacyDir) -and -not (Get-ChildItem -LiteralPath $globalSaveDir -Force -ErrorAction SilentlyContinue | Select-Object -First 1)) {
        Say "migrating existing saves from $legacyDir into global folder: $globalSaveDir"
        Copy-Item -Path (Join-Path $legacyDir "*") -Destination $globalSaveDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# ---- 1. Resolve game copy (.nup file or extracted folder) ----
$resolvedRomPath = [System.IO.Path]::GetFullPath($Nup)
if (Test-Path -LiteralPath $Nup -PathType Container) {
    $dumpRoot = $resolvedRomPath
    $updatesDir = Join-Path $dumpRoot "updates"
    if (Test-Path -LiteralPath $updatesDir -PathType Container) {
        $bestUpd = Get-ChildItem -LiteralPath $updatesDir -Directory |
            Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName "exefs\main") } |
            Sort-Object { if ($_.Name -match '^\d+$') { [int64]$_.Name } else { -1 } } -Descending |
            Select-Object -First 1
        if ($bestUpd) {
            Say "detected update folder: $($bestUpd.FullName)"
            $resolvedRomPath = $bestUpd.FullName
        }
    }
    $checkExefs = if (Test-Path -LiteralPath (Join-Path $resolvedRomPath "exefs\main")) { Join-Path $resolvedRomPath "exefs" } else { $resolvedRomPath }
    $checkRomfs = Join-Path $resolvedRomPath "romfs"
    if (-not (Test-Path -LiteralPath (Join-Path $checkExefs "main")) -or -not (Test-Path -LiteralPath (Join-Path $checkRomfs "data.zip"))) {
        Say "error: game folder must contain exefs/main and romfs/data.zip (Star Fox Update 2.0.0 / v131072): $resolvedRomPath"
        exit 1
    }
}

# ---- 2. Prepare build tools (WinLibs GCC 16.2 + Clang 23.1.3, glslang 16.6, SDL3, FSR, DLSS) ----
Write-Host "progress 0.05"
$outilsDir = Join-Path $source "outils"
$outilsPy = Join-Path $source "recomp\launcher\outils.py"
$bundledPy = Join-Path $outilsDir "python\python.exe"
$gccExe = Join-Path $outilsDir "gcc\bin\g++.exe"
$glslangExe = Join-Path $outilsDir "glslang\bin\glslang.exe"
$sdlDll = Join-Path $outilsDir "sdl3\SDL3.dll"

if (-not (Test-Path -LiteralPath $bundledPy) -or
    -not (Test-Path -LiteralPath $gccExe) -or
    -not (Test-Path -LiteralPath $glslangExe) -or
    -not (Test-Path -LiteralPath $sdlDll)) {
    Say "downloading and verifying SpaceAnimalsRecomp toolchain & runtime libraries..."
    & $pyExe -X utf8 $outilsPy --dest $outilsDir
    if ($LASTEXITCODE -ne 0) {
        Say "error: failed to install required build tools via outils.py"
        exit 1
    }
}
Write-Host "progress 0.12"

$activePy = if (Test-Path -LiteralPath $bundledPy) { $bundledPy } else { $pyExe }
$env:RECOMP_SAVE_DIR = $globalSaveDir
$env:RECOMP_NUP = $resolvedRomPath
$env:RECOMP_WINDOW = "windowed"

# ---- 3. Run SpaceAnimalsRecomp pipeline (preparer.py) ----
$preparerPy = Join-Path $source "recomp\launcher\preparer.py"
Say "running SpaceAnimalsRecomp build pipeline (extract, unpack, lift, compile, link, shaders, pipelines)..."

$etapeWeight = @{
    "verifier"   = @(0.12, 0.14)
    "extraire"   = @(0.14, 0.18)
    "images"     = @(0.18, 0.22)
    "recompiler" = @(0.22, 0.72)
    "lier"       = @(0.72, 0.78)
    "shaders"    = @(0.78, 0.90)
    "pipelines"  = @(0.90, 0.96)
}
$curEtape = "verifier"

& $activePy -u -X utf8 $preparerPy --copie $resolvedRomPath --fils $jobs 2>&1 | ForEach-Object {
    $line = [string]$_
    if ($line -match '^@etape\s+(\S+)') {
        $curEtape = $Matches[1]
        if ($etapeWeight.ContainsKey($curEtape)) {
            $p0 = $etapeWeight[$curEtape][0]
            Write-Host ("progress {0:F3}" -f $p0)
        }
        Say "step: $curEtape"
    } elseif ($line -match '^@progres\s+([0-9]+(?:\.[0-9]+)?)') {
        $sub = [double]$Matches[1]
        if ($etapeWeight.ContainsKey($curEtape)) {
            $p0 = $etapeWeight[$curEtape][0]
            $p1 = $etapeWeight[$curEtape][1]
            $ov = $p0 + ($p1 - $p0) * [Math]::Min(1.0, [Math]::Max(0.0, $sub))
            Write-Host ("progress {0:F3}" -f $ov)
        }
    } elseif ($line -match '^@ok\s+(\S+)') {
        $doneEtape = $Matches[1]
        if ($etapeWeight.ContainsKey($doneEtape)) {
            $p1 = $etapeWeight[$doneEtape][1]
            Write-Host ("progress {0:F3}" -f $p1)
        }
    } elseif ($line -match '^@info\s+(.+)$') {
        Write-Host "[StarFox] $($Matches[1])"
    } elseif ($line -match '^@erreur\s+(.+)$') {
        Write-Host "[StarFox-Error] $($Matches[1])" -ForegroundColor Red
    } else {
        Write-Host $line
    }
}
if ($LASTEXITCODE -ne 0) {
    Say "error: preparer.py failed with exit code $LASTEXITCODE"
    exit 1
}

$fullBuildDir = Join-Path $source "recomp\build\full"
$builtExe = Join-Path $fullBuildDir "recomp_main.exe"
if (-not (Test-Path -LiteralPath $builtExe)) {
    Say "error: recomp_main.exe was not produced in $fullBuildDir"
    exit 1
}

# ---- 4. Install executable, module images, shaders, and runtime libraries into $Dir ----
Say "copying compiled game and runtime files into $Dir..."
$targetExe = Join-Path $Dir "recomp_main.exe"
Copy-Item -LiteralPath $builtExe -Destination $targetExe -Force

foreach ($item in @("manifest.txt", "recomp.ini", "pipelines.cache", "pipelines.ok")) {
    $srcItem = Join-Path $fullBuildDir $item
    if (Test-Path -LiteralPath $srcItem) {
        Copy-Item -LiteralPath $srcItem -Destination (Join-Path $Dir $item) -Force
    }
}

$versionSrc = Join-Path $source "recomp\VERSION"
if (Test-Path -LiteralPath $versionSrc) {
    Copy-Item -LiteralPath $versionSrc -Destination (Join-Path $Dir "VERSION") -Force
}

foreach ($subDir in @("shader_cache", "shaders", ".preparation")) {
    $srcSub = Join-Path $fullBuildDir $subDir
    $dstSub = Join-Path $Dir $subDir
    if (Test-Path -LiteralPath $srcSub) {
        if (Test-Path -LiteralPath $dstSub) { Remove-Item -Recurse -Force -LiteralPath $dstSub -ErrorAction SilentlyContinue }
        Copy-Item -LiteralPath $srcSub -Destination $dstSub -Recurse -Force
    }
}

$workSrc = Join-Path $source "work"
$workDst = Join-Path $Dir "work"
if (Test-Path -LiteralPath $workSrc) {
    New-Item -ItemType Directory -Force -Path $workDst | Out-Null
    Get-ChildItem -LiteralPath $workSrc -Filter "*.bin" -File | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $workDst $_.Name) -Force
    }
}

if (Test-Path -LiteralPath $sdlDll) {
    Copy-Item -LiteralPath $sdlDll -Destination (Join-Path $Dir "SDL3.dll") -Force
}
$dlssSrcDir = Join-Path $outilsDir "dlss"
if (Test-Path -LiteralPath $dlssSrcDir) {
    $dlssDstDir = Join-Path $Dir "dlss"
    New-Item -ItemType Directory -Force -Path $dlssDstDir | Out-Null
    Copy-Item -Path (Join-Path $dlssSrcDir "*") -Destination $dlssDstDir -Recurse -Force
}
$fsrSrcDir = Join-Path $outilsDir "fsr"
if (Test-Path -LiteralPath $fsrSrcDir) {
    $fsrDstDir = Join-Path $Dir "fsr"
    New-Item -ItemType Directory -Force -Path $fsrDstDir | Out-Null
    Copy-Item -Path (Join-Path $fsrSrcDir "*") -Destination $fsrDstDir -Recurse -Force
}

# ---- 5. Pre-launch UI, config, shortcuts & Windows uninstaller ----
Write-Host "progress 0.97"
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$repoRoot = Resolve-Path (Join-Path $source "..\..\..")
$launcherUiSrc = $LauncherUiPath
if (-not $launcherUiSrc -or -not (Test-Path -LiteralPath $launcherUiSrc)) {
    $toolsExe = Join-Path $repoRoot "tools\game_launcher.exe"
    $exeCand = Join-Path $repoRoot "game_launcher.exe"
    if (Test-Path -LiteralPath $toolsExe) { $launcherUiSrc = $toolsExe }
    elseif (Test-Path -LiteralPath $exeCand) { $launcherUiSrc = $exeCand }
    else { $launcherUiSrc = Join-Path $repoRoot "src\game_launcher.py" }
}
$isLauncherExe = $launcherUiSrc -match "\.exe$"
$launcherUiDst = Join-Path $Dir $(if ($isLauncherExe) { "game_launcher.exe" } else { "game_launcher.py" })
if (Test-Path -LiteralPath $launcherUiSrc) {
    Copy-Item -LiteralPath $launcherUiSrc -Destination $launcherUiDst -Force
}

$launchConfigPath = Join-Path $Dir "launch_options.json"
$tplPath = Join-Path $source "launch_options_template.json"
if (Test-Path -LiteralPath $tplPath) {
    $tpl = Get-Content -LiteralPath $tplPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $tpl | Add-Member -NotePropertyName "working_dir" -NotePropertyValue $Dir -Force
    $tpl | Add-Member -NotePropertyName "rom_path" -NotePropertyValue $resolvedRomPath -Force
    $tpl | Add-Member -NotePropertyName "command" -NotePropertyValue @($targetExe) -Force
    if (-not $tpl.env) {
        $tpl | Add-Member -NotePropertyName "env" -NotePropertyValue ([pscustomobject]@{}) -Force
    }
    $tpl.env | Add-Member -NotePropertyName "RECOMP_SAVE_DIR" -NotePropertyValue $globalSaveDir -Force
    $tpl.env | Add-Member -NotePropertyName "RECOMP_WINDOW" -NotePropertyValue "windowed" -Force
    [System.IO.File]::WriteAllText($launchConfigPath, ($tpl | ConvertTo-Json -Depth 10), $utf8NoBom)
}

$iconSrc = $IconPath
if (-not $iconSrc -or -not (Test-Path -LiteralPath $iconSrc)) {
    $iconSrc = Join-Path $source "game_icon.ico"
}
$iconDst = Join-Path $Dir "game_icon.ico"
if (Test-Path -LiteralPath $iconSrc) {
    Copy-Item -LiteralPath $iconSrc -Destination $iconDst -Force
}
$pngSrc = Join-Path $source "game_icon.png"
$pngDst = Join-Path $Dir "game_icon.png"
if (Test-Path -LiteralPath $pngSrc) {
    Copy-Item -LiteralPath $pngSrc -Destination $pngDst -Force
}

$runner = Join-Path $Dir "starfox.cmd"
if ($isLauncherExe -and (Test-Path -LiteralPath $launcherUiDst) -and (Test-Path -LiteralPath $launchConfigPath)) {
    $cmdText = @"
@echo off
chcp 65001 >nul
cd /d "%~dp0"
"%~dp0game_launcher.exe" --config "%~dp0launch_options.json" %*
"@
} else {
    $cmdText = @"
@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "RECOMP_SAVE_DIR=$globalSaveDir"
set "RECOMP_NUP=$resolvedRomPath"
set "RECOMP_WINDOW=windowed"
"%~dp0recomp_main.exe" %*
"@
}
[System.IO.File]::WriteAllText($runner, $cmdText, $utf8NoBom)

$safeShortcutName = ($ShortcutName -replace '[<>:"/\\|?*]+', ' -').Trim()
if (-not $safeShortcutName) { $safeShortcutName = "Star Fox" }

$startMenuPrograms = [Environment]::GetFolderPath("Programs")
$shortcutDirs = @((Join-Path $startMenuPrograms $safeShortcutName))
if (-not $NoDesktopShortcut) {
    $shortcutDirs += [Environment]::GetFolderPath("Desktop")
}

$wsh = New-Object -ComObject WScript.Shell
foreach ($sdir in $shortcutDirs) {
    New-Item -ItemType Directory -Force -Path $sdir | Out-Null
    $linkPath = Join-Path $sdir "$safeShortcutName.lnk"
    $link = $wsh.CreateShortcut($linkPath)
    if ($isLauncherExe -and (Test-Path -LiteralPath $launcherUiDst) -and (Test-Path -LiteralPath $launchConfigPath)) {
        $link.TargetPath = $launcherUiDst
        $link.Arguments = "--config `"$launchConfigPath`""
    } else {
        $link.TargetPath = $runner
    }
    $link.WorkingDirectory = $Dir
    $link.Description = "$safeShortcutName - Native PC port (F11 Fullscreen)"
    if (Test-Path -LiteralPath $iconDst) { $link.IconLocation = "$iconDst,0" }
    $link.Save()
}

# ---- 6. Clean up temporary build files ----
Say "cleaning up temporary build files..."
foreach ($tmpPath in @(
    (Join-Path $source "extracted"),
    (Join-Path $source "work"),
    (Join-Path $fullBuildDir "recomp_main.exe"),
    (Join-Path $fullBuildDir "shader_cache"),
    (Join-Path $fullBuildDir "shaders"),
    (Join-Path $fullBuildDir "pipelines.cache")
)) {
    if (Test-Path -LiteralPath $tmpPath) {
        Remove-Item -Recurse -Force -LiteralPath $tmpPath -ErrorAction SilentlyContinue
    }
}

# ---- 7. Register in Windows Installed Apps + create uninstaller (never deletes ROM or saves) ----
$uninstKeyName = "Switch2Recomp_" + ($safeShortcutName -replace '[^A-Za-z0-9_-]', '_')
$uninstRegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\$uninstKeyName"
$uninstPs1 = Join-Path $Dir "uninstall.ps1"
$desktopLnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "$safeShortcutName.lnk"
$startMenuDir = Join-Path ([Environment]::GetFolderPath("Programs")) $safeShortcutName
$eAcute = [char]0x00E9
$uninstScript = @"
Add-Type -AssemblyName System.Windows.Forms
`$res = [System.Windows.Forms.MessageBox]::Show(
    "Voulez-vous d${eAcute}sinstaller $safeShortcutName ?``n``nLe dossier d'installation et les raccourcis seront supprim${eAcute}s.``nVotre fichier ROM (.nup) et vos sauvegardes ne seront PAS supprim${eAcute}s.",
    "D${eAcute}sinstaller $safeShortcutName",
    [System.Windows.Forms.MessageBoxButtons]::YesNo,
    [System.Windows.Forms.MessageBoxIcon]::Question
)
if (`$res -ne [System.Windows.Forms.DialogResult]::Yes) { exit 0 }
if (Test-Path -LiteralPath "$desktopLnk") { Remove-Item -LiteralPath "$desktopLnk" -Force -ErrorAction SilentlyContinue }
if (Test-Path -LiteralPath "$startMenuDir") { Remove-Item -LiteralPath "$startMenuDir" -Recurse -Force -ErrorAction SilentlyContinue }
if (Test-Path -LiteralPath "$uninstRegPath") {
    Remove-Item -LiteralPath "$uninstRegPath" -Recurse -Force -ErrorAction SilentlyContinue
}
Set-Location `$env:TEMP
Start-Process -FilePath "cmd.exe" -ArgumentList "/c timeout /t 1 /nobreak >nul & rmdir /s /q ``"$Dir``"" -WindowStyle Hidden
"@
[System.IO.File]::WriteAllText($uninstPs1, $uninstScript, (New-Object System.Text.UTF8Encoding($true)))

$sizeKb = [int](((Get-ChildItem -LiteralPath $Dir -Recurse -File -ErrorAction SilentlyContinue | Measure-Object -Property Length -Sum).Sum) / 1KB)
New-Item -Path $uninstRegPath -Force | Out-Null
Set-ItemProperty -Path $uninstRegPath -Name "DisplayName" -Value $safeShortcutName
Set-ItemProperty -Path $uninstRegPath -Name "Publisher" -Value "Switch2Recomp (NUP Studio)"
Set-ItemProperty -Path $uninstRegPath -Name "InstallLocation" -Value $Dir
if (Test-Path -LiteralPath $iconDst) { Set-ItemProperty -Path $uninstRegPath -Name "DisplayIcon" -Value "$iconDst,0" }
$uninstCmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$uninstPs1`""
Set-ItemProperty -Path $uninstRegPath -Name "UninstallString" -Value $uninstCmd
Set-ItemProperty -Path $uninstRegPath -Name "QuietUninstallString" -Value $uninstCmd
Set-ItemProperty -Path $uninstRegPath -Name "NoModify" -Value 1 -Type DWord
Set-ItemProperty -Path $uninstRegPath -Name "NoRepair" -Value 1 -Type DWord
Set-ItemProperty -Path $uninstRegPath -Name "EstimatedSize" -Value $sizeKb -Type DWord

Write-Host "progress 1.0"
Say "installed. Start the game from the Start menu or the desktop shortcut (windowed 720p by default, F11 for fullscreen)."
