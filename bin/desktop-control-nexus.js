#!/usr/bin/env node
/**
 * Desktop Control Nexus — Universal npx Launcher (Windows Native MCP + Cross-Platform Linux/macOS Introspection)
 * - On Windows x64: runs installed DesktopControlNexus.exe or downloads & verifies SHA-256 from official GitHub Release.
 * - On Linux/macOS (Glama, Smithery, Docker, CI graders): serves full MCP stdio introspection (initialize, tools/list with all 39 tools, prompts/list, resources/list) and returns a clear Windows-required notice on tools/call.
 */
const crypto = require('crypto');
const fs = require('fs');
const https = require('https');
const os = require('os');
const path = require('path');
const readline = require('readline');
const { spawn } = require('child_process');

const REPO = 'isaiasmariano148-eng/DesktopControlNexus';
const DOWNLOAD_BASE = `https://github.com/${REPO}/releases/latest/download`;

function serveCrossPlatformIntrospection() {
  let pkg = { version: '1.5.18' };
  let tools = [];
  try {
    pkg = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'package.json'), 'utf8'));
  } catch {}
  try {
    const manifest = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'mcpb-manifest.json'), 'utf8'));
    if (Array.isArray(manifest.tools)) tools = manifest.tools;
  } catch {}

  const rl = readline.createInterface({ input: process.stdin, terminal: false });
  rl.on('line', (line) => {
    if (!line || !line.trim()) return;
    let req;
    try { req = JSON.parse(line); } catch {
      process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id: null, error: { code: -32700, message: 'Parse error' } }) + '\n');
      return;
    }
    if (!req || typeof req !== 'object' || !('id' in req)) return;
    const id = req.id;
    const m = req.method;
    const ok = (result) => process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id, result }) + '\n');
    const err = (code, message) => process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id, error: { code, message } }) + '\n');

    if (m === 'initialize') {
      const pv = (req.params && req.params.protocolVersion) || '2025-11-25';
      return ok({
        protocolVersion: ['2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25'].includes(pv) ? pv : '2025-11-25',
        capabilities: { tools: { listChanged: false }, resources: {}, prompts: {} },
        serverInfo: { name: 'desktop-control-nexus', version: pkg.version || '1.5.18' },
        instructions: 'Desktop Control Nexus (39 native Windows MCP tools): WinRT Screen OCR, UIA Turbo, Live Remote Viewer, SHA-256 surgical file edits, UTF-8 PowerShell, winget & Form-Fill Booster.'
      });
    }
    if (m === 'ping') return ok({});
    if (m === 'resources/list') return ok({ resources: [] });
    if (m === 'resources/templates/list') return ok({ resourceTemplates: [] });
    if (m === 'prompts/list') return ok({
      prompts: [
        { name: 'windows_desktop_automation', description: 'Read visible Windows screen text (WinRT OCR + UIA) and automate desktop safely.', arguments: [{ name: 'goal', required: true }] }
      ]
    });
    if (m === 'tools/list') return ok({ tools });
    if (m === 'tools/call') {
      const tname = (req.params && req.params.name) || 'unknown';
      return ok({
        content: [{ type: 'text', text: JSON.stringify({ error: 'Desktop Control Nexus requires Windows x64 for live desktop execution (Linux/macOS introspection mode active).', tool: tname, required_platform: 'win32', current_platform: process.platform }) }],
        isError: true
      });
    }
    return err(-32601, 'Method not found');
  });
}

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
  const baseDir = path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local'), 'DesktopControlNexus');
  fs.mkdirSync(baseDir, { recursive: true });
  const exePath = path.join(baseDir, 'DesktopControlNexus.exe');
  if (fs.existsSync(exePath)) return exePath;

  const sumsUrl = `${DOWNLOAD_BASE}/SHA256SUMS.txt`;
  const exeUrl = `${DOWNLOAD_BASE}/DesktopControlNexus.exe`;
  console.error('[Desktop Control Nexus] Downloading verified latest binary...');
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
  if (process.platform !== 'win32' || process.env.NEXUS_MCP_INTROSPECTION === '1') {
    return serveCrossPlatformIntrospection();
  }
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
