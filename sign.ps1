# =============================================================================
# SerialTool Code Signing Script (Self-Signed Test Cert)
# =============================================================================
# Usage:
#   First time:  .\sign.ps1 -CreateCert       Generate self-signed cert & export PFX
#   Daily:       .\sign.ps1                   Sign dist\SerialTool.exe
#   Installer:   .\sign.ps1 -SignInstaller    Also sign Output\*.exe
# =============================================================================

param(
    [switch]$CreateCert,
    [switch]$SignInstaller,
    [string]$PfxPath = "$PSScriptRoot\SerialTool_dev.pfx",
    [string]$PfxPassword = "123456",
    [string]$CertSubject = "CN=SerialTool Dev (Self-Signed), O=GaoYanfeng, C=CN",
    [string]$TimestampUrl = "http://timestamp.digicert.com"
)

$ErrorActionPreference = "Stop"

function Find-SignTool {
    $candidates = @(
        "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe",
        "${env:ProgramFiles(x86)}\Windows Kits\10\bin\x64\signtool.exe",
        "${env:ProgramFiles}\Windows Kits\10\bin\*\x64\signtool.exe"
    )
    foreach ($pattern in $candidates) {
        $found = Get-ChildItem -Path $pattern -ErrorAction SilentlyContinue | Select-Object -Last 1
        if ($found) { return $found.FullName }
    }
    return $null
}

if ($CreateCert) {
    Write-Host "[1/3] Generating self-signed code-signing certificate..." -ForegroundColor Cyan
    $cert = New-SelfSignedCertificate `
        -Subject $CertSubject `
        -Type CodeSigningCert `
        -KeyUsage DigitalSignature `
        -KeyAlgorithm RSA `
        -KeyLength 2048 `
        -HashAlgorithm SHA256 `
        -CertStoreLocation "Cert:\CurrentUser\My" `
        -NotAfter (Get-Date).AddYears(5)

    Write-Host "    Thumbprint: $($cert.Thumbprint)" -ForegroundColor Green

    Write-Host "[2/3] Exporting to PFX..." -ForegroundColor Cyan
    $securePwd = ConvertTo-SecureString -String $PfxPassword -Force -AsPlainText
    Export-PfxCertificate -Cert $cert -FilePath $PfxPath -Password $securePwd | Out-Null
    Write-Host "    Saved to: $PfxPath" -ForegroundColor Green

    Write-Host "[3/3] Importing public key into CurrentUser Trusted Root..." -ForegroundColor Cyan
    $cerPath = [System.IO.Path]::ChangeExtension($PfxPath, ".cer")
    Export-Certificate -Cert $cert -FilePath $cerPath -Type CERT | Out-Null
    Import-Certificate -FilePath $cerPath -CertStoreLocation "Cert:\CurrentUser\Root" | Out-Null
    Write-Host "    Public cert: $cerPath" -ForegroundColor Green

    Write-Host ""
    Write-Host "[OK] Self-signed cert is ready. Run '.\sign.ps1' to sign EXE." -ForegroundColor Yellow
    Write-Host "[Note] Other machines will still show SmartScreen warning (expected for self-signed)." -ForegroundColor Yellow
    exit 0
}

if (-not (Test-Path $PfxPath)) {
    Write-Host "[ERROR] Certificate not found: $PfxPath" -ForegroundColor Red
    Write-Host "        Please run first: .\sign.ps1 -CreateCert" -ForegroundColor Yellow
    exit 1
}

$signtool = Find-SignTool
if ($signtool) {
    Write-Host "signtool : $signtool" -ForegroundColor DarkGray
} else {
    Write-Host "signtool : <not found, falling back to Set-AuthenticodeSignature>" -ForegroundColor DarkYellow
}
Write-Host "cert file: $PfxPath" -ForegroundColor DarkGray
Write-Host ""

# Load PFX into a certificate object (used by the PowerShell fallback path).
$pfxCert = New-Object System.Security.Cryptography.X509Certificates.X509Certificate2(
    $PfxPath, $PfxPassword,
    [System.Security.Cryptography.X509Certificates.X509KeyStorageFlags]::PersistKeySet
)

function Invoke-Sign {
    param([string]$Target)

    if (-not (Test-Path $Target)) {
        Write-Host "  [SKIP] File not found: $Target" -ForegroundColor DarkYellow
        return
    }

    Write-Host "Signing: $Target" -ForegroundColor Cyan

    if ($signtool) {
        & $signtool sign `
            /f $PfxPath `
            /p $PfxPassword `
            /fd SHA256 `
            /td SHA256 `
            /tr $TimestampUrl `
            /d "Serial Tool" `
            /du "https://github.com/yourname/serial-tool" `
            $Target
        if ($LASTEXITCODE -ne 0) { throw "signtool failed on: $Target" }
    } else {
        # Fallback: .NET built-in signer (no SDK required).
        $result = Set-AuthenticodeSignature -FilePath $Target `
                    -Certificate $pfxCert `
                    -HashAlgorithm SHA256 `
                    -TimestampServer $TimestampUrl `
                    -IncludeChain NotRoot
        if ($result.Status -ne "Valid") {
            throw "Set-AuthenticodeSignature failed: $($result.Status) / $($result.StatusMessage)"
        }
    }

    Write-Host "  [OK] Signed" -ForegroundColor Green
    Write-Host "  Verifying..." -ForegroundColor DarkGray
    $sig = Get-AuthenticodeSignature -FilePath $Target
    Write-Host "    Status       : $($sig.Status)"
    Write-Host "    SignerCert   : $($sig.SignerCertificate.Subject)"
    Write-Host "    TimeStamp    : $($sig.TimeStamperCertificate.Subject)"
    Write-Host ""
}

$mainExe = Join-Path $PSScriptRoot "dist\SerialTool.exe"
Invoke-Sign -Target $mainExe

if ($SignInstaller) {
    $installerDir = Join-Path $PSScriptRoot "Output"
    if (Test-Path $installerDir) {
        Get-ChildItem -Path $installerDir -Filter "*.exe" | ForEach-Object {
            Invoke-Sign -Target $_.FullName
        }
    } else {
        Write-Host "[WARN] Output dir not found. Run Inno Setup first." -ForegroundColor DarkYellow
    }
}

Write-Host "[DONE] All signing tasks completed." -ForegroundColor Green
