#!/usr/bin/env node
/**
 * Starts Desktop Control Nexus as an MCP server over stdio.
 * If the program is not installed yet, downloads one exact release and checks its SHA-256 before running it.
 */
const crypto = require('crypto');
const fs = require('fs');
const https = require('https');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');

const VERSION = '1.6.10';
const SHA256 = 'f2752b5bb282b402c8fb4cf45df35c272df3339cdcd02f1a6486920174e84f4f';
const URL = `https://github.com/isaiasmariano148-eng/DesktopControlNexus/releases/download/v${VERSION}/DesktopControlNexus.exe`;

function download(url, redirectsLeft = 5) {
  return new Promise((resolve, reject) => {
    https.get(url, { headers: { 'User-Agent': 'desktop-control-nexus-plugin' } }, (res) => {
      if (res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) {
        res.resume();
        if (!redirectsLeft) return reject(new Error('Too many redirects'));
        return resolve(download(res.headers.location, redirectsLeft - 1));
      }
      if (res.statusCode !== 200) {
        res.resume();
        return reject(new Error(`HTTP ${res.statusCode}`));
      }
      const parts = [];
      res.on('data', (part) => parts.push(part));
      res.on('end', () => resolve(Buffer.concat(parts)));
      res.on('error', reject);
    }).on('error', reject);
  });
}

async function program() {
  const folder = path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local'), 'DesktopControlNexus');
  const exe = path.join(folder, 'DesktopControlNexus.exe');
  if (fs.existsSync(exe)) return exe;
  console.error(`[Desktop Control Nexus] Downloading version ${VERSION}...`);
  const data = await download(URL);
  const actual = crypto.createHash('sha256').update(data).digest('hex');
  if (actual !== SHA256) throw new Error(`SHA-256 mismatch: expected ${SHA256}, got ${actual}`);
  fs.mkdirSync(folder, { recursive: true });
  const temporary = `${exe}.tmp.${process.pid}`;
  fs.writeFileSync(temporary, data);
  fs.renameSync(temporary, exe);
  return exe;
}

(async () => {
  if (process.platform !== 'win32') throw new Error('This plugin works only on Windows 10 or 11 (64-bit).');
  const child = spawn(await program(), ['--mcp'], { stdio: 'inherit' });
  child.on('error', (error) => { console.error('[Desktop Control Nexus]', error.message); process.exit(1); });
  child.on('exit', (code) => process.exit(code ?? 0));
})().catch((error) => {
  console.error('[Desktop Control Nexus]', error.message);
  process.exit(1);
});
