<#
.SYNOPSIS
    Vérifie ou installe un pilote de caméra virtuelle DirectShow sur Windows 10/11 pour vcam-switch.
.DESCRIPTION
    Deux options légères (sans avoir à laisser OBS Studio ouvert en RAM) :
      1. Unity Capture (recommandé si vous ne voulez pas installer OBS : léger, multi-instances).
      2. Pilote OBS Virtual Camera seul (si OBS Studio est déjà installé sur Windows).
    Exécuter dans un terminal PowerShell Administrateur.
#>

param(
    [switch]$InstallUnityCapture
)

$ErrorActionPreference = "Stop"

Write-Host "=== Diagnostic Pilote Caméra Virtuelle Windows pour vcam-switch ===" -ForegroundColor Cyan

# Vérifie les filtres DirectShow enregistrés dans le registre (CLSID Video Input Devices)
$dshowKey = "HKLM:\SOFTWARE\Classes\CLSID\{860BB310-5D01-11d0-BD3B-00A0C911CE86}\Instance"
$foundUnity = $false
$foundObs = $false

if (Test-Path $dshowKey) {
    Get-ChildItem $dshowKey | ForEach-Object {
        $friendly = (Get-ItemProperty $_.PSPath -ErrorAction SilentlyContinue).FriendlyName
        if ($friendly -like "*Unity Video Capture*") {
            Write-Host "[OK] Unity Capture détecté : $friendly" -ForegroundColor Green
            $foundUnity = $true
        }
        if ($friendly -like "*OBS Virtual Camera*") {
            Write-Host "[OK] OBS Virtual Camera détecté : $friendly (utilisable SANS ouvrir OBS Studio)" -ForegroundColor Green
            $foundObs = $true
        }
    }
}

if (($foundUnity -or $foundObs) -and -not $InstallUnityCapture) {
    Write-Host ""
    Write-Host "Votre machine Windows dispose déjà d'un pilote compatible !" -ForegroundColor Green
    Write-Host "Lancez simplement : vcam doctor" -ForegroundColor Yellow
    exit 0
}

# Vérifie si OBS est installé mais que sa DLL n'est pas enregistrée
$obsInstallBat = "C:\Program Files\obs-studio\data\obs-plugins\win-dshow\virtualcam-install.bat"
if ((Test-Path $obsInstallBat) -and -not $foundObs -and -not $InstallUnityCapture) {
    Write-Host "[INFO] OBS Studio détecté mais son pilote virtuel n'est pas enregistré." -ForegroundColor Yellow
    Write-Host "Enregistrement de la DLL OBS Virtual Camera (sans lancer OBS)..."
    Start-Process -FilePath "cmd.exe" -ArgumentList "/c `"$obsInstallBat`"" -Verb RunAs -Wait
    Write-Host "[OK] Pilote OBS Virtual Camera enregistré. Lancez 'vcam doctor'." -ForegroundColor Green
    exit 0
}

Write-Host ""
Write-Host "Installation recommandée sans OBS : Unity Capture (DirectShow, open-source, léger)" -ForegroundColor Cyan
Write-Host "Source officielle : https://github.com/schellingb/UnityCapture" -ForegroundColor Gray

if (-not $InstallUnityCapture) {
    Write-Host ""
    Write-Host "Pour télécharger et enregistrer Unity Capture automatiquement, relancez :" -ForegroundColor Yellow
    Write-Host "  powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows-driver.ps1 -InstallUnityCapture" -ForegroundColor White
    Write-Host ""
    Write-Host "Ou installez OBS Studio (https://obsproject.com/) une seule fois — vcam pilotera ensuite sa caméra virtuelle SANS ouvrir OBS." -ForegroundColor Gray
    exit 0
}

# Vérifie les privilèges Administrateur
$isAdmin = ([Security.Principal.WindowsPrincipal] [Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)
if (-not $isAdmin) {
    Write-Error "Veuillez exécuter ce script dans un PowerShell en tant qu'Administrateur pour enregistrer le filtre DirectShow."
    exit 1
}

$installDir = Join-Path $env:ProgramData "vcam-switch\UnityCapture"
New-Item -ItemType Directory -Force -Path $installDir | Out-Null
$zipPath = Join-Path $env:TEMP "UnityCapture.zip"

Write-Host "[1/3] Téléchargement de Unity Capture..."
Invoke-WebRequest -Uri "https://github.com/schellingb/UnityCapture/archive/refs/heads/master.zip" -OutFile $zipPath

Write-Host "[2/3] Extraction dans $installDir..."
Expand-Archive -Path $zipPath -DestinationPath $installDir -Force
Remove-Item $zipPath -Force

$dll64 = Get-ChildItem -Path $installDir -Recurse -Filter "UnityCaptureFilter64.dll" | Select-Object -First 1
if (-not $dll64) {
    Write-Error "UnityCaptureFilter64.dll introuvable après extraction."
    exit 1
}

Write-Host "[3/3] Enregistrement DirectShow (regsvr32)..."
$proc = Start-Process -FilePath "regsvr32.exe" -ArgumentList "/s `"$($dll64.FullName)`"" -Wait -PassThru
if ($proc.ExitCode -ne 0) {
    Write-Error "Échec de regsvr32 (code $($proc.ExitCode))."
    exit 1
}

Write-Host ""
Write-Host "[OK] Unity Capture installé et enregistré !" -ForegroundColor Green
Write-Host "Redémarrez votre navigateur/Zoom puis lancez : vcam doctor" -ForegroundColor Yellow
