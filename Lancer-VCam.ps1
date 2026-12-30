#requires -Version 5.1
<#
.SYNOPSIS
    Installe VCam Switch dans ce dossier et diffuse son unique MP4 en boucle.
.DESCRIPTION
    Sous Windows, lancer sans argument. Le script ne change pas la politique
    PowerShell de la machine. Le mode -Test ne lance aucun service ni webcam.
.EXAMPLE
    .\Lancer-VCam.ps1
.EXAMPLE
    .\Lancer-VCam.ps1 -Test
.EXAMPLE
    .\Lancer-VCam.ps1 -Etat
.EXAMPLE
    .\Lancer-VCam.ps1 -Arreter
#>
[CmdletBinding(DefaultParameterSetName = 'Start')]
param(
    [Parameter(ParameterSetName = 'Test')][switch]$Test,
    [Parameter(ParameterSetName = 'Status')][switch]$Etat,
    [Parameter(ParameterSetName = 'Stop')][switch]$Arreter
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
# Les sondes Python et le signal "pilote absent" ont leurs propres codes de sortie.
$PSNativeCommandUseErrorActionPreference = $false
$WindowsHost = [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT
$Project = Join-Path $PSScriptRoot 'vcam-switch'
$Manifest = Join-Path $Project 'pyproject.toml'
$Launcher = Join-Path $Project 'src/vcam/launch_mp4.py'
$EnvironmentDir = Join-Path $PSScriptRoot '.venv-vcam'
$Python = if ($WindowsHost) { Join-Path $EnvironmentDir 'Scripts/python.exe' }
          else { Join-Path $EnvironmentDir 'bin/python' }

function Test-VCamPython {
    param([string]$Executable, [string[]]$Options = @())
    if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) { return $false }
    try {
        & $Executable @Options -I -c 'import sys; sys.exit(int(sys.version_info < (3,11) or sys.maxsize <= 2**32))' 2>$null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false }
}

function Find-VCamPython {
    if ($WindowsHost) {
        $py = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($py) {
            foreach ($version in @('-3.13', '-3.12', '-3.11', '-3')) {
                if (Test-VCamPython $py.Source @($version)) {
                    return @{Path = $py.Source; Options = @($version)}
                }
            }
        }
        # Les installations par utilisateur ne sont pas toujours sur le PATH courant.
        foreach ($base in @("$env:LOCALAPPDATA\Programs\Python", $env:ProgramFiles)) {
            foreach ($version in @('313','312','311','314')) {
                $candidate = Join-Path $base "Python$version\python.exe"
                if (Test-VCamPython $candidate) {
                    return @{Path = $candidate; Options = @()}
                }
            }
        }
        $names = @('python.exe','python3.exe')
    } else { $names = @('python3','python') }
    foreach ($name in $names) {
        foreach ($app in @(Get-Command $name -CommandType Application -All -ErrorAction SilentlyContinue)) {
            if ($app.Source -like '*\Microsoft\WindowsApps\python*.exe') { continue }
            if (Test-VCamPython $app.Source) {
                return @{Path = $app.Source; Options = @()}
            }
        }
    }
}

function Install-VCamPrerequisite {
    param([string]$Id, [string]$Label, [string]$Url, [string[]]$Options = @())
    $winget = Get-Command winget.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $winget) { throw "WinGet absent. Installez $Label depuis $Url puis relancez." }
    $answer = Read-Host "Installer $Label avec WinGet ? [O/n]"
    if ($answer -notin @('', 'o', 'oui', 'y', 'yes')) {
        throw "Installation interrompue. Source officielle de $Label : $Url"
    }
    & $winget.Source install --exact --id $Id --source winget --architecture x64 @Options
    if ($LASTEXITCODE -ne 0) { throw "WinGet a échoué pour $Label (code $LASTEXITCODE). Voir $Url" }
}

function Initialize-VCam {
    if (-not (Test-VCamPython $Python)) {
        $base = Find-VCamPython
        if (-not $base -and $WindowsHost) {
            Install-VCamPrerequisite 'Python.Python.3.13' 'Python 3.13 x64' 'https://www.python.org/downloads/windows/' @('--scope','user')
            $base = Find-VCamPython
        }
        if (-not $base) { throw 'Python 3.11 ou plus récent en 64 bits est requis. Rouvrez le terminal après installation.' }
        Write-Host 'Création de l''environnement Python local…' -ForegroundColor Cyan
        $options = $base.Options
        & $base.Path @options -I -m venv $EnvironmentDir
        if ($LASTEXITCODE -ne 0 -or -not (Test-VCamPython $Python)) {
            throw 'Création de .venv-vcam impossible. Vérifiez les droits du dossier et Python.'
        }
    }
    $stamp = Join-Path $EnvironmentDir 'vcam-install.txt'
    $signature = (Get-FileHash -LiteralPath $Manifest -Algorithm SHA256).Hash + '|' + $Project
    $installed = (Test-Path -LiteralPath $stamp) -and ([IO.File]::ReadAllText($stamp) -ceq $signature)
    if ($installed) {
        $probe = 'import cv2, numpy, pyvirtualcam, typer, vcam.daemon'
        if ($WindowsHost) { $probe += ', pystray' }
        & $Python -I -c $probe 2>$null
        $installed = $LASTEXITCODE -eq 0
    }
    if (-not $installed) {
        Write-Host 'Installation de VCam et de ses dépendances…' -ForegroundColor Cyan
        & $Python -I -m pip install --disable-pip-version-check --no-input -e $Project
        if ($LASTEXITCODE -ne 0) { throw 'Échec de pip. Vérifiez Internet et la version de Python.' }
        & $Python -I -m pip check
        if ($LASTEXITCODE -ne 0) { throw 'Dépendances Python incomplètes.' }
        [IO.File]::WriteAllText($stamp, $signature)
    }
}

$lock = $null
$exitCode = 0
try {
    if ($Etat -or $Arreter) {
        if (-not (Test-VCamPython $Python)) { throw 'VCam n''est pas encore installé dans ce dossier.' }
        $command = if ($Arreter) { 'stop' } else { 'status' }
        & $Python -I -m vcam $command
        if ($LASTEXITCODE -ne 0) { throw 'Commande VCam impossible. Vérifiez si le moteur est démarré.' }
    } else {
        $videos = @(Get-ChildItem -LiteralPath $PSScriptRoot -File -Force |
            Where-Object { $_.Extension -ieq '.mp4' })
        if ($videos.Count -ne 1) {
            throw "Il faut exactement un MP4 à côté du script. Fichiers trouvés : $($videos.Count)."
        }
        $video = $videos[0]
        if ($video.Length -eq 0) { throw "Le MP4 est vide : $($video.Name)" }
        if (-not (Test-Path -LiteralPath $Manifest) -or -not (Test-Path -LiteralPath $Launcher)) {
            throw 'Le dossier vcam-switch est incomplet. Extrayez le dépôt entier.'
        }
        if (-not $WindowsHost -and -not $Test) { throw 'La diffusion rapide nécessite Windows. Le mode -Test est disponible ici.' }
        Write-Host "Vidéo sélectionnée : $($video.Name)" -ForegroundColor Cyan
        $lockPath = Join-Path $PSScriptRoot '.vcam-launch.lock'
        try {
            $lock = [IO.FileStream]::new($lockPath, [IO.FileMode]::OpenOrCreate, [IO.FileAccess]::ReadWrite,
                [IO.FileShare]::None, 1, [IO.FileOptions]::DeleteOnClose)
        } catch [IO.IOException] { throw 'Un lancement est déjà en cours ou le dossier est inaccessible.' }
        Initialize-VCam
        $mode = if ($Test) { 'test' } else { 'start' }
        & $Python -I -m vcam.launch_mp4 $mode $video.FullName
        $result = $LASTEXITCODE
        if ($result -eq 20 -and $WindowsHost -and -not $Test) {
            $repair = Join-Path $env:ProgramFiles 'obs-studio\data\obs-plugins\win-dshow\virtualcam-install.bat'
            if (-not (Test-Path -LiteralPath $repair)) {
                Install-VCamPrerequisite 'OBSProject.OBSStudio' 'OBS Studio et sa caméra virtuelle' 'https://obsproject.com/'
                & $Python -I -m vcam.launch_mp4 $mode $video.FullName
                $result = $LASTEXITCODE
            }
            if ($result -eq 20) {
                throw "Pilote absent. Si OBS est installé, exécutez en administrateur le fichier officiel $repair puis relancez."
            }
        }
        if ($result -ne 0) { throw "VCam n'a pas pu valider la diffusion (code $result)." }
    }
} catch {
    [Console]::Error.WriteLine("VCam : " + $_.Exception.Message)
    $exitCode = 1
} finally {
    if ($null -ne $lock) { $lock.Dispose() }
}
exit $exitCode
