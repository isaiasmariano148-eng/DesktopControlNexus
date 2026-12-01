"""Desktop Control Nexus — Privacy-First Sanitized Issue Reporter & Diagnostics Pipeline.

Allows users (via GUI or MCP tool `nexus_report_issue`) to report bugs, security issues,
update failures, or suggestions cleanly:
- Automatically redacts personal paths (`C:\\Users\\<redacted>`), emails, API keys, and tokens.
- Saves a bounded local diagnostic receipt (`support_reports/<receipt>.json`, max 100 files).
- Generates a 1-click pre-filled GitHub Issue URL targeting the official repository so external
  users can submit reports directly into the Nexus automated triage queue.
- When running locally with Nexus AI Collab Hub reachable (or configured webhook), can also
  deliver sanitized diagnostics directly to the local Nexus recovery queue.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import secrets
import time
import urllib.parse
from pathlib import Path
from typing import Any

from nexus_entitlement import EntitlementDenied, no_links

PUBLIC_ISSUES_NEW_URL = 'https://github.com/isaiasmariano148-eng/DesktopControlNexus/issues/new'
VALID_CATEGORIES = ('bug', 'crash', 'security', 'update_failure', 'ux_feedback')

_REDACT_PATTERNS = (
    (re.compile(r'([A-Za-z]:\\Users\\)[^\\\s/"\']+', re.I), r'\1<redacted>'),
    (re.compile(r'(/home/|/Users/)[^/\s"\']+', re.I), r'\1<redacted>'),
    (re.compile(r'\b(sk-[A-Za-z0-9_\-]{12,}|gh[pousr]_[A-Za-z0-9_]{16,}|AIza[0-9A-Za-z\-_]{20,})\b'), '<redacted_token>'),
    (re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b'), '<redacted_email>'),
    (re.compile(r'(?i)(password|passwd|secret|api[_-]?key|token)\s*[:=]\s*\S+'), r'\1=<redacted>'),
)


def sanitize_text(text: str, max_len: int = 1200) -> str:
    if not isinstance(text, str):
        return ''
    cleaned = text.strip()[:max_len]
    for pattern, repl in _REDACT_PATTERNS:
        cleaned = pattern.sub(repl, cleaned)
    return cleaned


def build_sanitized_report(
    *,
    version: str,
    edition: str,
    category: str,
    title: str,
    description: str,
    steps_to_reproduce: str = '',
    recent_receipts: list[dict[str, Any]] | None = None,
    update_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if category not in VALID_CATEGORIES:
        raise EntitlementDenied(f'Category must be one of: {", ".join(VALID_CATEGORIES)}')
    clean_title = sanitize_text(title, 140)
    clean_desc = sanitize_text(description, 1500)
    if len(clean_title) < 4 or len(clean_desc) < 8:
        raise EntitlementDenied('Please provide a clear title (>=4 chars) and description (>=8 chars)')
    clean_steps = sanitize_text(steps_to_reproduce, 800)

    safe_receipts = []
    for item in (recent_receipts or [])[-10:]:
        if isinstance(item, dict):
            safe_receipts.append({
                'ts': item.get('ts'),
                'tool': str(item.get('tool', ''))[:64],
                'ok': bool(item.get('ok')),
                'duration_ms': item.get('duration_ms'),
                'receipt': str(item.get('receipt', ''))[:16],
            })

    safe_update = None
    if isinstance(update_state, dict):
        safe_update = {
            'auto_update_enabled': bool(update_state.get('auto_update_enabled', True)),
            'last_result': str(update_state.get('last_result', 'unknown'))[:40],
            'available_version': update_state.get('available_version'),
            'last_applied_version': update_state.get('last_applied_version'),
            'last_error': sanitize_text(str(update_state.get('last_error') or ''), 180) or None,
        }

    report = {
        'schema': 1,
        'receipt_id': secrets.token_hex(12),
        'created_at': int(time.time()),
        'product': 'Desktop Control Nexus',
        'version': version,
        'edition': edition,
        'os': f'{platform.system()} {platform.release()} ({platform.machine()})',
        'category': category,
        'title': clean_title,
        'description': clean_desc,
        'steps_to_reproduce': clean_steps,
        'recent_audit_receipts': safe_receipts,
        'update_state': safe_update,
        'privacy_note': 'Automatically redacted local paths, emails, and credentials. Zero passive telemetry.',
    }
    canonical = json.dumps(report, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')
    report['bundle_sha256'] = hashlib.sha256(canonical).hexdigest()
    return report


def build_github_issue_url(report: dict[str, Any]) -> str:
    label_map = {
        'bug': 'bug',
        'crash': 'bug,priority:high',
        'security': 'security',
        'update_failure': 'updater,bug',
        'ux_feedback': 'enhancement',
    }
    tag = report['category'].upper()
    issue_title = f"[{tag}][v{report['version']}] {report['title']}"
    body_lines = [
        '### Resumo do Relato (Desktop Control Nexus)',
        report['description'],
        '',
    ]
    if report.get('steps_to_reproduce'):
        body_lines.extend(['### Passos para reproduzir', report['steps_to_reproduce'], ''])
    body_lines.extend([
        '### Diagnóstico Sanitizado (sem dados pessoais ou segredos)',
        f"- **Versão:** `{report['version']}`",
        f"- **Edição:** `{report['edition']}`",
        f"- **Sistema:** `{report['os']}`",
        f"- **Recibo ID:** `{report['receipt_id']}`",
        f"- **SHA-256 do pacote:** `{report['bundle_sha256'][:24]}`",
    ])
    if report.get('update_state'):
        body_lines.append(f"- **Estado de atualização:** `{json.dumps(report['update_state'], ensure_ascii=False)}`")
    if report.get('recent_audit_receipts'):
        body_lines.extend([
            '',
            '```json',
            json.dumps(report['recent_audit_receipts'][-5:], ensure_ascii=False, indent=2),
            '```',
        ])
    params = urllib.parse.urlencode({
        'title': issue_title[:200],
        'labels': label_map.get(report['category'], 'bug'),
        'body': '\n'.join(body_lines)[:3500],
    })
    return f'{PUBLIC_ISSUES_NEW_URL}?{params}'


def save_local_report(app_dir: Path, report: dict[str, Any]) -> Path:
    folder = no_links(Path(app_dir) / 'support_reports')
    folder.mkdir(parents=True, exist_ok=True)
    existing = sorted(folder.glob('*.json'), key=lambda p: p.stat().st_mtime)
    while len(existing) >= 100:
        oldest = existing.pop(0)
        oldest.unlink(missing_ok=True)
    target = no_links(folder / f"{report['receipt_id']}.json")
    with target.open('x', encoding='utf8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    return target
