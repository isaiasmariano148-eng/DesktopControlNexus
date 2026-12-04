#!/usr/bin/env node
/**
 * Desktop Control Nexus — Universal npx Launcher (Windows Native MCP + Local Dashboard)
 * Downloads and verifies DesktopControlNexus.exe against official SHA256SUMS.txt on first run,
 * or launches the already-installed local binary with zero telemetry.
 */
const crypto = require('crypto');
const fs = require('fs');
const https = require('https');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

const REPO = 'isaiasmariano148-eng/DesktopControlNexus';
const VERSION = '1.5.0';
const TAG = `v${VERSION}`;

function download(url, dest) {
  return new Promise((resolve, reject) => {
    const req = https.get(url, { headers: { 'User-Agent': 'desktop-control-nexus-npx' } }, (res) => {
      if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) {
        return resolve(download(res.headers.location, dest));
      }
      if (res.statusCode !== 200) return reject(new Error(`HTTP ${res.statusCode} for ${url}`));
      if (!dest) {
        let data = '';
        res.on('data', (c) => (data += c));
        res.on('end', () => resolve(data));
        return;
      }
      const out = fs.createWriteStream(dest);
      res.pipe(out);
      out.on('finish', () => out.close(() => resolve(dest)));
      out.on('error', reject);
    });
    req.on('error', reject);
  });
}

async function ensureBinary() {
  if (process.platform !== 'win32') {
    console.error('[Desktop Control Nexus] Native Windows executable requires Windows x64.');
    process.exit(1);
  }
  const baseDir = path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local'), 'DesktopControlNexus');
  fs.mkdirSync(baseDir, { recursive: true });
  const exePath = path.join(baseDir, 'DesktopControlNexus.exe');
  if (fs.existsSync(exePath)) return exePath;

  const sumsUrl = `https://github.com/${REPO}/releases/download/${TAG}/SHA256SUMS.txt`;
  const exeUrl = `https://github.com/${REPO}/releases/download/${TAG}/DesktopControlNexus.exe`;
  console.error(`[Desktop Control Nexus] Downloading verified ${TAG} binary...`);
  const sumsText = await download(sumsUrl);
  const match = sumsText.match(/([a-f0-9]{64})\s+DesktopControlNexus\.exe/i);
  if (!match) throw new Error('SHA256SUMS.txt missing DesktopControlNexus.exe hash');
  const expected = match[1].toLowerCase();
  const tmpPath = `${exePath}.tmp.${process.pid}`;
  await download(exeUrl, tmpPath);
  const actual = crypto.createHash('sha256').update(fs.readFileSync(tmpPath)).digest('hex');
  if (actual !== expected) {
    fs.unlinkSync(tmpPath);
    throw new Error(`SHA-256 mismatch: expected ${expected}, got ${actual}`);
  }
  fs.renameSync(tmpPath, exePath);
  return exePath;
}

(async () => {
  try {
    const exe = await ensureBinary();
    const args = process.argv.slice(2);
    const child = spawn(exe, args.length ? args : ['--mcp'], { stdio: 'inherit' });
    child.on('exit', (code) => process.exit(code ?? 0));
  } catch (err) {
    console.error('[Desktop Control Nexus] Launch failed:', err.message);
    process.exit(1);
  }
})();
