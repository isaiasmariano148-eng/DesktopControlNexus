<#
.SYNOPSIS
  Authenticode Code-Signing Pipeline for DesktopControlNexus.exe (Microsoft SmartScreen / OV / EV / Azure Trusted Signing).

.DESCRIPTION
  Supports 3 modes:
  1. Azure Trusted Signing (recommended $9.99/mo Microsoft official cloud HSM — instant SmartScreen reputation):
     Set AZURE_TRUSTED_SIGNING_ENDPOINT, AZURE_TRUSTED_SIGNING_ACCOUNT, AZURE_TRUSTED_SIGNING_PROFILE.
  2. Standard OV/EV PFX / Hardware Token via Windows SDK signtool.exe + DigiCert RFC3161 SHA-256 timestamp:
     Set NEXUS_PFX_PATH and NEXUS_PFX_PASSWORD (or NEXUS_CERT_THUMBPRINT in Cert:\CurrentUser\My).
  3. Local Dev Self-Signed Verification (-DevSelfSigned) for testing signature verification gates locally.
#>
param(
    [string]$BinaryPath = "dist\DesktopControlNexus.exe",
    [switch]$DevSelfSigned,
    [switch]$GenerateSmartScreenPacket
)
$ErrorActionPreference = "Stop"

if (-not (Test-Path $BinaryPath)) {
    throw "Binary not found: $BinaryPath"
}

if ($GenerateSmartScreenPacket) {
    $hash = (Get-FileHash -Path $BinaryPath -Algorithm SHA256).Hash.ToLower()
    $size = (Get-Item $BinaryPath).Length
    $packet = [ordered]@{
        product = "Desktop Control Nexus"
        publisher = "Nexus IA by BeFree (Isaias Mariano)"
        license = "MIT"
        binary_name = (Split-Path $BinaryPath -Leaf)
        size_bytes = $size
        sha256 = $hash
        free_microsoft_wdsi_submission_url = "https://www.microsoft.com/en-us/wdsi/filesubmission"
        submission_track = "Software developer (Free $0 Microsoft Defender SmartScreen false-positive & reputation clearance)"
        zero_warning_cli_install = "npx -y desktop-control-nexus"
        slsa_provenance_verify_cmd = "gh attestation verify DesktopControlNexus.exe --repo isaiasmariano148-eng/DesktopControlNexus"
        openssf_best_practices_url = "https://www.bestpractices.dev/en/projects/17861"
    }
    $outPath = Join-Path (Split-Path $BinaryPath -Parent) "SMARTSCREEN_FREE_SUBMISSION.json"
    [System.IO.File]::WriteAllText($outPath, ($packet | ConvertTo-Json -Depth 4), (New-Object System.Text.UTF8Encoding($false)))
    Write-Output "SMARTSCREEN_PACKET_READY: $outPath (sha256=$hash)"
}

$signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin" -Recurse -Filter "signtool.exe" -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -match "x64\\signtool\.exe$" } |
    Sort-Object FullName -Descending |
    Select-Object -First 1

if ($env:AZURE_TRUSTED_SIGNING_ACCOUNT -and $signtool) {
    Write-Output "[Authenticode] Signing with Microsoft Azure Trusted Signing..."
    & $signtool.FullName sign /v /debug /fd SHA256 /tr "http://timestamp.acs.microsoft.com" /td SHA256 `
        /dlib "$env:LOCALAPPDATA\Microsoft\MicrosoftArtifactSigningClientTools\Azure.CodeSigning.Dlib.dll" `
        /dmdf "trusted_signing_metadata.json" $BinaryPath
} elseif ($env:NEXUS_CERT_THUMBPRINT -and $signtool) {
    Write-Output "[Authenticode] Signing with Certificate Store Thumbprint..."
    & $signtool.FullName sign /sha1 $env:NEXUS_CERT_THUMBPRINT /fd SHA256 /tr "http://timestamp.digicert.com" /td SHA256 $BinaryPath
} elseif ($env:NEXUS_PFX_PATH -and (Test-Path $env:NEXUS_PFX_PATH) -and $signtool) {
    Write-Output "[Authenticode] Signing with PFX certificate + RFC3161 timestamp..."
    & $signtool.FullName sign /f $env:NEXUS_PFX_PATH /p $env:NEXUS_PFX_PASSWORD /fd SHA256 /tr "http://timestamp.digicert.com" /td SHA256 $BinaryPath
} elseif ($DevSelfSigned) {
    Write-Output "[Authenticode] Applying local self-signed CodeSigning certificate for dev audit..."
    $cert = Get-ChildItem Cert:\CurrentUser\My -CodeSigningCert | Where-Object { $_.Subject -eq "CN=Nexus IA by BeFree Dev" } | Select-Object -First 1
    if (-not $cert) {
        $cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject "CN=Nexus IA by BeFree Dev" -CertStoreLocation "Cert:\CurrentUser\My" -KeyAlgorithm RSA -KeyLength 3072 -HashAlgorithm SHA256
    }
    Set-AuthenticodeSignature -FilePath $BinaryPath -Certificate $cert -HashAlgorithm SHA256 | Out-Null
} else {
    Write-Output "[Authenticode] No commercial OV/EV or Azure Trusted Signing credentials set in env; binary remains attested via Sigstore Cosign (.sigstore.json) + GitHub SLSA Level 3."
    exit 0
}

$verify = Get-AuthenticodeSignature -FilePath $BinaryPath
Write-Output ("AUTHENTICODE_RESULT: Status={0} | Subject={1}" -f $verify.Status, $verify.SignerCertificate.Subject)
