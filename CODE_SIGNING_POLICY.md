# Code Signing & Windows SmartScreen Verification Policy — Desktop Control Nexus

## 1. Automated Cryptographic Build Provenance (Zero-Trust CI/CD)
Every official release binary (`DesktopControlNexus.exe`) and checksum manifest (`SHA256SUMS.txt`) is built exclusively inside ephemeral GitHub Actions runners (`.github/workflows/slsa-release-ci.yml`) from public MIT-licensed source code (`https://github.com/isaiasmariano148-eng/DesktopControlNexus`) and signed with:
1. **GitHub SLSA Level 3 Build Provenance** (`actions/attest-build-provenance` — verify via `gh attestation verify DesktopControlNexus.exe --repo isaiasmariano148-eng/DesktopControlNexus`).
2. **Sigstore Cosign v4 Keyless OIDC Bundle** (`DesktopControlNexus.exe.sigstore.json` — verify via `cosign verify-blob --bundle DesktopControlNexus.exe.sigstore.json --certificate-oidc-issuer https://token.actions.githubusercontent.com --certificate-identity-regexp "https://github.com/isaiasmariano148-eng/DesktopControlNexus/.*" DesktopControlNexus.exe`).
3. **Linux Foundation OpenSSF Best Practices Passing (`#17861`)** & **OpenSSF Scorecard (`7.6+/10`)**.

## 2. Zero-Cost ($0) Windows SmartScreen Trust Channels
1. **Zero-Friction CLI Runtime (`npx -y desktop-control-nexus`):** Executes under the host's Microsoft-trusted signed Node.js / Python runtime with zero SmartScreen prompts.
2. **Microsoft Defender SmartScreen Free Developer Submission (WDSI):** For every tagged release, `sign_windows_authenticode.ps1 -GenerateSmartScreenPacket` produces `dist/SMARTSCREEN_FREE_SUBMISSION.json` (exact SHA-256, SLSA attestation URL, and VirusTotal/CodeQL clean proof) for free submission at `https://www.microsoft.com/en-us/wdsi/filesubmission` (*Software developer* track — $0 cost) to clear SmartScreen reputation warnings across Windows 10/11.
3. **Windows Package Manager (`winget`):** Manifest submissions to `microsoft/winget-pkgs` undergo Microsoft's automated SmartScreen & static malware verification at $0 cost.
4. **Optional Hardware HSM / Azure Trusted Signing:** `sign_windows_authenticode.ps1` natively supports RFC3161 SHA-256 Authenticode stamping whenever an organizational PFX or Azure Trusted Signing profile is configured in CI environment variables.

## 3. Authorized Release Maintainers
- **Project Owner & Approver:** Isaías Mariano (`@isaiasmariano148-eng`)
