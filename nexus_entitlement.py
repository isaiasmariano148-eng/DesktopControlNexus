"""Desktop Control Nexus v1.0.0 — Dual-Mode Entitlement, Commercial Quotas & Rolling Owner Policy.

Strictly separates:
1. Internal Owner Edition (`owner_full`): Free, unrestricted across owner-configured Nexus roots
   with rolling 24h daily session persistence (auto-extends on use while not revoked/paused).
2. External Commercial Editions (`local_free`, `pro`, `business`): Enforces the published
   pricing & quota tiers (Free R$0/US$0/EUR0 read-only 15k ops/mo; Pro 100k ops/mo;
   Business 300k ops/mo) backed by HMAC-signed entitlement tokens or local SQLite Ledger.
3. Local privacy: 100% local verification, no network phone-home.
"""
from __future__ import annotations

import difflib
import hashlib
import hmac
import json
import os
import re
import sqlite3
import tempfile
import time
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class EntitlementDenied(ValueError):
    """Raised when an operation is not authorized by active edition, consent, or quota."""


EDITION_TIERS = (
    'local_free',
    'essential',
    'pro',
    'edu_student',
    'edu_teacher',
    'edu_classroom_seat',
    'edu_federal_institution',
    'ultra',
    'business_free',
    'business',
    'business_platinum',
    'business_black',
    'owner_full',
)

LICENSED_EDITIONS = (
    'essential',
    'pro',
    'edu_student',
    'edu_teacher',
    'edu_classroom_seat',
    'edu_federal_institution',
    'ultra',
    'business_free',
    'business',
    'business_platinum',
    'business_black',
)

ELEVATED_EDITIONS = frozenset(('owner_full', *LICENSED_EDITIONS))

MAX_CLASSROOM_SEATS = 30
MAX_ACTIVE_CLASSROOMS_PER_TEACHER = 3
MAX_EDUCATION_TTL_DAYS = 180
ULTRA_EDUCATION_DISCOUNT_PCT = 30
PUBLIC_SCHOOL_TEACHER_DISCOUNT_PCT = 50
AUTO_PRO_TRIAL_DAYS = 7
AUTO_PRO_TRIAL_OPERATIONS = 30_000
MAX_CLASSROOM_CHURN_24H = 5
STUDENT_REJOIN_COOLDOWN_SECONDS = 86400
MAX_STUDENT_REJOINS_PER_SEMESTER = 2
ONLINE_PRESENCE_WINDOW_SECONDS = 300
MAX_ANNOUNCEMENT_LEN = 280

CONSUMER_EMAIL_DOMAINS = frozenset((
    'gmail.com', 'googlemail.com', 'hotmail.com', 'hotmail.com.br',
    'outlook.com', 'outlook.com.br', 'live.com', 'msn.com',
    'yahoo.com', 'yahoo.com.br', 'icloud.com', 'me.com',
    'proton.me', 'protonmail.com', 'aol.com', 'gmx.com',
    'uol.com.br', 'bol.com.br', 'terra.com.br', 'ig.com.br', 'globo.com',
))

BRAZIL_PUBLIC_ACADEMIC_DOMAINS = frozenset((
    'usp.br', 'unicamp.br', 'unesp.br', 'unb.br', 'uerj.br', 'uenf.br',
    'ufrj.br', 'ufmg.br', 'ufrgs.br', 'ufsc.br', 'ufpr.br', 'ufpe.br',
    'ufba.br', 'ufc.br', 'ufpa.br', 'ufg.br', 'ufes.br', 'ufpb.br',
    'ufrn.br', 'ufal.br', 'ufs.br', 'ufpi.br', 'ufma.br', 'ufam.br',
    'ufac.br', 'ufro.br', 'ufrr.br', 'ufmt.br', 'ufms.br', 'ufop.br',
    'ufjf.br', 'ufv.br', 'ufla.br', 'ufu.br', 'ufscar.br', 'unifesp.br',
    'uff.br', 'ufrrj.br', 'unirio.br', 'ufsj.br', 'ufvjm.br', 'unifei.edu.br',
    'ufabc.edu.br', 'utfpr.edu.br', 'cefetmg.br', 'cefet-rj.br',
    'udesc.br', 'uece.br', 'uema.br', 'uel.br', 'uem.br', 'uepg.br',
    'unioeste.br', 'unicentro.br', 'uepb.edu.br', 'upe.br', 'uefs.br',
    'uesb.br', 'uesc.br', 'uneb.br', 'fatec.sp.gov.br', 'ita.br', 'ime.eb.br',
))

BRAZIL_FEDERAL_HIGHER_ED_DOMAINS = frozenset((
    'unb.br', 'ufrj.br', 'ufmg.br', 'ufrgs.br', 'ufsc.br', 'ufpr.br', 'ufpe.br',
    'ufba.br', 'ufc.br', 'ufpa.br', 'ufg.br', 'ufes.br', 'ufpb.br', 'ufrn.br',
    'ufal.br', 'ufs.br', 'ufpi.br', 'ufma.br', 'ufam.br', 'ufac.br', 'ufro.br',
    'ufrr.br', 'ufmt.br', 'ufms.br', 'ufop.br', 'ufjf.br', 'ufv.br', 'ufla.br',
    'ufu.br', 'ufscar.br', 'unifesp.br', 'uff.br', 'ufrrj.br', 'unirio.br',
    'ufsj.br', 'ufvjm.br', 'unifei.edu.br', 'ufabc.edu.br', 'utfpr.edu.br',
    'cefetmg.br', 'cefet-rj.br', 'ita.br', 'ime.eb.br',
))

PUBLIC_SCHOOL_TEACHER_DOMAINS = frozenset((
    # Brazil state/municipal public education networks
    'educacao.sp.gov.br', 'professor.educacao.sp.gov.br', 'educacao.mg.gov.br',
    'educacao.rj.gov.br', 'educacao.ba.gov.br', 'educacao.pe.gov.br',
    'educacao.ce.gov.br', 'escola.pr.gov.br', 'educar.rs.gov.br', 'edu.df.gov.br',
    'sme.prefeitura.sp.gov.br', 'rioeduca.net',
    # France Ministry of National Education
    'education.gouv.fr',
    # Spain regional public school networks
    'educa.madrid.org', 'g.educaand.es', 'xtec.cat', 'edu.gva.es',
    'educa.jcyl.es', 'edu.xunta.gal', 'educastur.org', 'educacion.navarra.es',
))

INTL_UNIVERSITY_DOMAINS = frozenset((
    # France universities & grandes ecoles
    'sorbonne-universite.fr', 'ens.fr', 'polytechnique.edu', 'sciencespo.fr',
    'universite-paris-saclay.fr', 'u-paris.fr', 'univ-lyon1.fr', 'univ-amu.fr',
    # Spain universities
    'ucm.es', 'uam.es', 'upm.es', 'us.es', 'uv.es', 'ugr.es', 'unizar.es', 'ub.edu', 'upc.edu',
))

FREE_TOOLS = frozenset((
    'nexus_status',
    'nexus_workspace',
    'nexus_list_directory',
    'nexus_read_file',
    'nexus_read_text',
    'nexus_read_multiple_files',
    'nexus_file_info',
    'nexus_search_files',
    'nexus_search_content',
    'nexus_inspect_document',
    'nexus_get_config',
    'nexus_usage_stats',
    'nexus_list_processes',
    'nexus_report_issue',
    'nexus_system_telemetry',
    'nexus_form_booster',
    'nexus_read_screen_text',
))

WRITE_AND_EXEC_TOOLS = frozenset((
    'nexus_write_file',
    'nexus_edit_block',
    'nexus_create_directory',
    'nexus_move_file',
    'nexus_delete_file',
    'nexus_start_process',
    'nexus_read_process_output',
    'nexus_interact_with_process',
    'nexus_list_sessions',
    'nexus_force_terminate',
    'nexus_manage_apps',
))

GUI_REMOTE_TOOLS = frozenset((
    'nexus_screen_capture',
    'nexus_mouse_move',
    'nexus_mouse_click',
    'nexus_mouse_scroll',
    'nexus_keyboard_type',
    'nexus_keyboard_hotkey',
    'nexus_list_windows',
    'nexus_focus_window',
    'nexus_open_url',
    'nexus_ui_turbo',
    'nexus_clipboard',
))

ALL_TOOLS = FREE_TOOLS | WRITE_AND_EXEC_TOOLS | GUI_REMOTE_TOOLS

COMMERCIAL_PLANS: dict[str, dict[str, Any]] = {
    'local_free': {
        'code': 'free',
        'monthly_operations': 15_000,
        'includes_pro_trial_days': AUTO_PRO_TRIAL_DAYS,
        'pro_trial_monthly_operations': AUTO_PRO_TRIAL_OPERATIONS,
        'card_required': False,
        'permanent_free': True,
        'write_enabled': False,
        'process_enabled': False,
        'multi_root': False,
        'markets': {
            'BR': {'currency': 'BRL', 'month_minor': 0, 'year_minor': 0},
            'US': {'currency': 'USD', 'month_minor': 0, 'year_minor': 0},
            'EUR_ZONE': {'currency': 'EUR', 'month_minor': 0, 'year_minor': 0},
        },
    },
    'essential': {
        'code': 'essential',
        'monthly_operations': 60_000,
        'max_concurrent_sessions': 2,
        'trial_days': 0,
        'trial_card_required': True,
        'downgrade_to_free': True,
        'write_enabled': True,
        'process_enabled': True,
        'multi_root': False,
        'markets': {
            'BR': {'currency': 'BRL', 'month_minor': 990, 'year_minor': 7900},
            'US': {'currency': 'USD', 'month_minor': 290, 'year_minor': 2400},
            'EUR_ZONE': {'currency': 'EUR', 'month_minor': 270, 'year_minor': 2200},
        },
    },
    'pro': {
        'code': 'pro',
        'monthly_operations': 100_000,
        'max_concurrent_sessions': 4,
        'trial_days': 0,
        'trial_card_required': True,
        'downgrade_to_free': True,
        'write_enabled': True,
        'process_enabled': True,
        'multi_root': True,
        'markets': {
            'BR': {'currency': 'BRL', 'month_minor': 1490, 'year_minor': 11900},
            'US': {'currency': 'USD', 'month_minor': 490, 'year_minor': 3900},
            'EUR_ZONE': {'currency': 'EUR', 'month_minor': 450, 'year_minor': 3600},
        },
    },
    'edu_student': {
        'code': 'edu_student',
        'monthly_operations': 100_000,
        'max_concurrent_sessions': 4,
        'card_required': False,
        'downgrade_to_free': True,
        'write_enabled': True,
        'process_enabled': True,
        'multi_root': True,
        'ultra_upgrade_discount_pct': ULTRA_EDUCATION_DISCOUNT_PCT,
        'renewal_days': MAX_EDUCATION_TTL_DAYS,
        'markets': {
            'BR': {'currency': 'BRL', 'month_minor': 0, 'year_minor': 0},
            'US': {'currency': 'USD', 'month_minor': 0, 'year_minor': 0},
            'EUR_ZONE': {'currency': 'EUR', 'month_minor': 0, 'year_minor': 0},
        },
    },
    'edu_teacher': {
        'code': 'edu_teacher',
        'monthly_operations': 100_000,
        'max_concurrent_sessions': 4,
        'card_required': False,
        'downgrade_to_free': True,
        'write_enabled': True,
        'process_enabled': True,
        'multi_root': True,
        'max_classroom_seats': MAX_CLASSROOM_SEATS,
        'max_active_classrooms': MAX_ACTIVE_CLASSROOMS_PER_TEACHER,
        'ultra_upgrade_discount_pct': ULTRA_EDUCATION_DISCOUNT_PCT,
        'renewal_days': MAX_EDUCATION_TTL_DAYS,
        'markets': {
            'BR': {'currency': 'BRL', 'month_minor': 0, 'year_minor': 0},
            'US': {'currency': 'USD', 'month_minor': 0, 'year_minor': 0},
            'EUR_ZONE': {'currency': 'EUR', 'month_minor': 0, 'year_minor': 0},
        },
    },
    'edu_classroom_seat': {
        'code': 'edu_classroom_seat',
        'monthly_operations': 50_000,
        'max_concurrent_sessions': 2,
        'card_required': False,
        'downgrade_to_free': True,
        'write_enabled': True,
        'process_enabled': True,
        'multi_root': False,
        'renewal_days': MAX_EDUCATION_TTL_DAYS,
        'markets': {
            'BR': {'currency': 'BRL', 'month_minor': 0, 'year_minor': 0},
            'US': {'currency': 'USD', 'month_minor': 0, 'year_minor': 0},
            'EUR_ZONE': {'currency': 'EUR', 'month_minor': 0, 'year_minor': 0},
        },
    },
    'edu_federal_institution': {
        'code': 'edu_federal_institution',
        'monthly_operations': 500_000,
        'max_concurrent_sessions': 16,
        'card_required': False,
        'downgrade_to_free': True,
        'write_enabled': True,
        'process_enabled': True,
        'multi_root': True,
        'renewal_days': MAX_EDUCATION_TTL_DAYS,
        'markets': {
            'BR': {'currency': 'BRL', 'month_minor': 0, 'year_minor': 0},
            'US': {'currency': 'USD', 'month_minor': 0, 'year_minor': 0},
            'EUR_ZONE': {'currency': 'EUR', 'month_minor': 0, 'year_minor': 0},
        },
    },
    'ultra': {
        'code': 'ultra',
        'monthly_operations': 350_000,
        'max_concurrent_sessions': 12,
        'trial_days': 0,
        'trial_card_required': True,
        'downgrade_to_free': True,
        'write_enabled': True,
        'process_enabled': True,
        'multi_root': True,
        'student_discount_pct': ULTRA_EDUCATION_DISCOUNT_PCT,
        'public_school_discount_pct': PUBLIC_SCHOOL_TEACHER_DISCOUNT_PCT,
        'markets': {
            'BR': {'currency': 'BRL', 'month_minor': 2990, 'year_minor': 23900, 'edu_month_minor': 2090, 'edu_year_minor': 16730},
            'US': {'currency': 'USD', 'month_minor': 990, 'year_minor': 7900, 'edu_month_minor': 690, 'edu_year_minor': 5530},
            'EUR_ZONE': {'currency': 'EUR', 'month_minor': 950, 'year_minor': 7500, 'edu_month_minor': 665, 'edu_year_minor': 5250},
        },
    },
    'business_free': {
        'code': 'business_free',
        'monthly_operations': 30_000,
        'max_concurrent_sessions': 2,
        'tools_included': 20,
        'card_required': False,
        'permanent_free': True,
        'requires_corporate_verification': True,
        'write_enabled': True,
        'process_enabled': False,
        'multi_root': True,
        'markets': {
            'BR': {'currency': 'BRL', 'month_minor': 0, 'year_minor': 0},
            'US': {'currency': 'USD', 'month_minor': 0, 'year_minor': 0},
            'EUR_ZONE': {'currency': 'EUR', 'month_minor': 0, 'year_minor': 0},
        },
    },
    'business': {
        'code': 'business_prime',
        'monthly_operations': 500_000,
        'max_concurrent_sessions': 12,
        'trial_days': 7,
        'trial_requires_corporate_verification': True,
        'downgrade_to_free': True,
        'write_enabled': True,
        'process_enabled': True,
        'multi_root': True,
        'markets': {
            'BR': {'currency': 'BRL', 'month_minor': 4990, 'year_minor': 44900},
            'US': {'currency': 'USD', 'month_minor': 1690, 'year_minor': 14900},
            'EUR_ZONE': {'currency': 'EUR', 'month_minor': 1590, 'year_minor': 13900},
        },
    },
    'business_platinum': {
        'code': 'business_platinum',
        'monthly_operations': 750_000,
        'max_concurrent_sessions': 24,
        'trial_days': 7,
        'trial_requires_corporate_verification': True,
        'downgrade_to_free': True,
        'write_enabled': True,
        'process_enabled': True,
        'multi_root': True,
        'markets': {
            'BR': {'currency': 'BRL', 'month_minor': 6990, 'year_minor': 62900},
            'US': {'currency': 'USD', 'month_minor': 2290, 'year_minor': 19900},
            'EUR_ZONE': {'currency': 'EUR', 'month_minor': 2190, 'year_minor': 18900},
        },
    },
    'business_black': {
        'code': 'business_black',
        'monthly_operations': 1_200_000,
        'max_concurrent_sessions': 48,
        'trial_days': 7,
        'trial_requires_corporate_verification': True,
        'downgrade_to_free': True,
        'write_enabled': True,
        'process_enabled': True,
        'multi_root': True,
        'markets': {
            'BR': {'currency': 'BRL', 'month_minor': 9990, 'year_minor': 89900},
            'US': {'currency': 'USD', 'month_minor': 3290, 'year_minor': 28900},
            'EUR_ZONE': {'currency': 'EUR', 'month_minor': 2990, 'year_minor': 26900},
        },
    },
    'owner_full': {
        'code': 'owner_internal',
        'monthly_operations': None,  # Unlimited for Nexus owner & local AI agents
        'card_required': False,
        'write_enabled': True,
        'process_enabled': True,
        'multi_root': True,
        'rolling_daily_persistence': True,
    },
}


def no_links(path: Path) -> Path:
    p = Path(path)
    try:
        for x in (p, *p.parents):
            if x.is_symlink() or getattr(x, 'is_junction', lambda: False)():
                raise EntitlementDenied('Redirected path refused')
    except OSError as exc:
        raise EntitlementDenied('Path unavailable') from exc
    return p


def _atomic_write_json(target: Path, payload: dict[str, Any]) -> None:
    target = no_links(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', encoding='utf8', dir=target.parent, delete=False) as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
        tmp = Path(f.name)
    try:
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def validate_project_root(path: Path, *, owner_mode: bool = False) -> Path:
    p = no_links(Path(path))
    if not p.is_absolute() or not p.is_dir():
        raise EntitlementDenied('Authorized folder must be an existing absolute directory')
    if p == Path(p.anchor) or p == Path.home():
        raise EntitlementDenied('Por segurança do Windows, escolha uma pasta de trabalho específica (ex.: Documentos ou D:\\Projetos), não o disco inteiro ou a pasta raiz do perfil.')
    blocked = {'windows', 'program files', 'program files (x86)', 'programdata', '.ssh', '.aws'}
    if not owner_mode:
        blocked |= {'appdata', '.git'}
    if any(part.lower() in blocked for part in p.parts):
        raise EntitlementDenied('Protected system or credential folder refused')
    return p.resolve()


class QuotaStore:
    """Lightweight WAL SQLite quota counter for external commercial editions."""

    def __init__(self, db_path: Path):
        self.db_path = no_links(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn:
            try:
                conn.execute('PRAGMA journal_mode=WAL')
            except sqlite3.OperationalError:
                pass
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS monthly_quota(
                    account TEXT NOT NULL,
                    month TEXT NOT NULL,
                    ops INTEGER NOT NULL DEFAULT 0 CHECK(ops >= 0),
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY(account, month)
                )
                """
            )
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10, isolation_level=None)
        conn.execute('PRAGMA busy_timeout=10000')
        # Every tool call counts one operation. Forcing the disk to flush each time took 1 to 2 s on slow disks.
        # WAL with NORMAL stays consistent after a crash; a power cut can only lose the last few counts.
        conn.execute('PRAGMA synchronous=NORMAL')
        if hasattr(conn, 'setconfig'):  # Python 3.12+: do not flush the log into the database on every close
            conn.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
        return conn

    def consume(self, account: str, limit: int | None, units: int = 1, now: int | None = None) -> dict[str, Any]:
        ts = int(time.time() if now is None else now)
        month = datetime.fromtimestamp(ts, timezone.utc).strftime('%Y-%m')
        if limit is None:
            return {'allowed': True, 'month': month, 'used': None, 'limit': None, 'remaining': None}
        with closing(self._connect()) as conn:
            conn.execute('BEGIN IMMEDIATE')
            try:
                row = conn.execute(
                    'SELECT ops FROM monthly_quota WHERE account=? AND month=?',
                    (account, month),
                ).fetchone()
                used = int(row[0]) if row else 0
                if used + units > limit:
                    conn.rollback()
                    return {
                        'allowed': False,
                        'month': month,
                        'used': used,
                        'limit': limit,
                        'remaining': max(0, limit - used),
                    }
                new_used = used + units
                conn.execute(
                    """
                    INSERT INTO monthly_quota(account, month, ops, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(account, month) DO UPDATE SET ops=excluded.ops, updated_at=excluded.updated_at
                    """,
                    (account, month, new_used, ts),
                )
                conn.commit()
                return {
                    'allowed': True,
                    'month': month,
                    'used': new_used,
                    'limit': limit,
                    'remaining': max(0, limit - new_used),
                }
            except Exception:
                conn.rollback()
                raise

    def usage(self, account: str, limit: int | None, now: int | None = None) -> dict[str, Any]:
        ts = int(time.time() if now is None else now)
        month = datetime.fromtimestamp(ts, timezone.utc).strftime('%Y-%m')
        if limit is None:
            return {'month': month, 'used': 0, 'limit': None, 'remaining': None}
        with closing(self._connect()) as conn:
            row = conn.execute(
                'SELECT ops FROM monthly_quota WHERE account=? AND month=?',
                (account, month),
            ).fetchone()
        used = int(row[0]) if row else 0
        return {'month': month, 'used': used, 'limit': limit, 'remaining': max(0, limit - used)}


def verify_academic_email(email: str) -> dict[str, Any]:
    """Validate institutional academic e-mail (Brazilian public universities, IFs, .edu.br, .edu, .ac.*).

    Local privacy: returns only normalized domain, category, and SHA-256 digest of the email.
    """
    if not isinstance(email, str):
        raise EntitlementDenied('Institutional email must be a string')
    cleaned = email.strip().lower()
    if not cleaned or len(cleaned) > 254 or any(c.isspace() for c in cleaned):
        raise EntitlementDenied('Invalid institutional email format')
    if not re.fullmatch(r'[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,24}', cleaned):
        raise EntitlementDenied('Invalid institutional email format')
    _, domain = cleaned.rsplit('@', 1)
    if '..' in domain or domain.startswith('.') or domain.endswith('.') or domain.startswith('-'):
        raise EntitlementDenied('Invalid institutional email domain')

    digest = hashlib.sha256(cleaned.encode('utf8')).hexdigest()
    if domain in CONSUMER_EMAIL_DOMAINS:
        return {
            'eligible': False,
            'domain': domain,
            'institution_category': 'consumer_blocked',
            'email_sha256': digest,
            'reason': 'Consumer email providers are not eligible for Nexus Education',
        }

    category: str | None = None
    is_federal = False
    is_public_school = False
    local_part = cleaned.split('@', 1)[0]

    if domain in BRAZIL_FEDERAL_HIGHER_ED_DOMAINS or any(domain.endswith('.' + d) for d in BRAZIL_FEDERAL_HIGHER_ED_DOMAINS):
        category = 'brazil_federal_institution'
        is_federal = True
    elif re.fullmatch(r'(?:[a-z0-9-]+\.)?if[a-z]{2,8}\.edu\.br', domain) or re.fullmatch(r'(?:[a-z0-9-]+\.)?uf[a-z]{1,6}\.br', domain):
        category = 'brazil_federal_institution'
        is_federal = True
    elif domain in BRAZIL_PUBLIC_ACADEMIC_DOMAINS or any(domain.endswith('.' + d) for d in BRAZIL_PUBLIC_ACADEMIC_DOMAINS):
        category = 'brazil_public_university'
    elif (
        domain in PUBLIC_SCHOOL_TEACHER_DOMAINS
        or any(domain.endswith('.' + d) for d in PUBLIC_SCHOOL_TEACHER_DOMAINS)
        or re.fullmatch(r'(?:[a-z0-9-]+\.)?ac-[a-z-]+\.fr', domain)
        or re.fullmatch(r'(?:[a-z0-9-]+\.)?(?:seduc|seed|sme|prof)\.[a-z]{2}\.gov\.br', domain)
        or re.fullmatch(r'(?:[a-z0-9-]+\.)?k12\.[a-z]{2}\.us', domain)
    ):
        category = 'public_school_teacher'
        is_public_school = True
    elif domain.endswith('.edu.br'):
        category = 'brazil_academic_edu_br'
    elif (
        domain in INTL_UNIVERSITY_DOMAINS
        or any(domain.endswith('.' + d) for d in INTL_UNIVERSITY_DOMAINS)
        or re.fullmatch(r'(?:[a-z0-9-]+\.)?(?:univ|etu)-[a-z0-9-]+\.fr', domain)
        or domain.endswith('.edu')
        or re.search(r'\.(?:ac|edu)\.[a-z]{2}$', domain)
    ):
        category = 'international_academic'

    if not category:
        return {
            'eligible': False,
            'domain': domain,
            'institution_category': 'unrecognized',
            'email_sha256': digest,
            'reason': 'Unrecognized academic domain; submit institutional enrollment proof for manual review',
        }

    teacher_hint = (
        is_public_school
        or domain.startswith('prof.')
        or domain.startswith('professor.')
        or bool(re.match(r'^(?:prof|docente|faculty|teacher)[._-]', local_part))
    )

    researcher_hint = bool(re.match(r'^(?:pesq|pesquisador|researcher|research|lab|ppg|pos|phd|doutorando|mestrando|postdoc)[._-]?', local_part)) or domain.startswith(('lab.', 'ppg.', 'pesquisa.', 'research.'))

    return {
        'eligible': True,
        'domain': domain,
        'institution_category': category,
        'email_sha256': digest,
        'pro_free_eligible': True,
        'is_federal_institution': is_federal,
        'federal_enterprise_free_eligible': is_federal,
        'is_public_school_teacher': is_public_school,
        'public_school_discount_pct': PUBLIC_SCHOOL_TEACHER_DISCOUNT_PCT if is_public_school else 0,
        'detected_role': 'teacher' if teacher_hint else ('researcher' if researcher_hint else 'student_or_faculty'),
        'is_researcher': bool(researcher_hint) and not teacher_hint,
        'ultra_discount_pct': ULTRA_EDUCATION_DISCOUNT_PCT,
        'max_renewal_days': MAX_EDUCATION_TTL_DAYS,
        'access_term': 'semester',
        'access_term_days': MAX_EDUCATION_TTL_DAYS,
        'reverify_required': True,
    }


def verify_corporate_email(email: str, cnpj: str = '') -> dict[str, Any]:
    """Verify corporate email domain (+ optional 14-digit Brazilian CNPJ) for Empresas Free & 7-day corporate trial."""
    if not isinstance(email, str):
        raise EntitlementDenied('Corporate email must be a string')
    cleaned = email.strip().lower()
    if not cleaned or len(cleaned) > 254 or any(c.isspace() for c in cleaned):
        raise EntitlementDenied('Invalid corporate email format')
    if not re.fullmatch(r'[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,24}', cleaned):
        raise EntitlementDenied('Invalid corporate email format')
    _, domain = cleaned.rsplit('@', 1)
    digest = hashlib.sha256(cleaned.encode('utf8')).hexdigest()
    if domain in CONSUMER_EMAIL_DOMAINS:
        return {
            'eligible': False,
            'domain': domain,
            'email_sha256': digest,
            'reason': 'Use a corporate email domain (consumer providers like Gmail/Outlook are not accepted for Empresas)',
        }
    clean_cnpj = re.sub(r'\D+', '', str(cnpj or ''))
    cnpj_valid = len(clean_cnpj) == 14 and len(set(clean_cnpj)) > 1
    return {
        'eligible': True,
        'domain': domain,
        'email_sha256': digest,
        'cnpj_verified': cnpj_valid,
        'business_free_eligible': True,
        'business_trial_days': 7,
    }


def issue_classroom_invite(
    *,
    teacher_email: str,
    classroom_id: str,
    classroom_name: str,
    secret: str,
    max_seats: int = MAX_CLASSROOM_SEATS,
    ttl_days: int = MAX_EDUCATION_TTL_DAYS,
    now: int | None = None,
) -> dict[str, Any]:
    """Issue an HMAC-signed classroom invite (Canva Education model, capped at 30 seats and 180 days)."""
    if not isinstance(secret, str) or len(secret) < 16:
        raise EntitlementDenied('Strong signing secret required')
    academic = verify_academic_email(teacher_email)
    if not academic['eligible']:
        raise EntitlementDenied('Verified institutional teacher email required to create a classroom')
    if not isinstance(classroom_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{4,48}', classroom_id):
        raise EntitlementDenied('Invalid classroom_id')
    clean_name = str(classroom_name or '').strip()
    if not clean_name or len(clean_name) > 80:
        raise EntitlementDenied('Invalid classroom_name')
    seats = int(max_seats)
    if not 1 <= seats <= MAX_CLASSROOM_SEATS:
        raise EntitlementDenied(f'Classroom seat limit must be between 1 and {MAX_CLASSROOM_SEATS}')
    days = int(ttl_days)
    if not 1 <= days <= MAX_EDUCATION_TTL_DAYS:
        raise EntitlementDenied(f'Classroom invite TTL must be between 1 and {MAX_EDUCATION_TTL_DAYS} days')

    ts = int(time.time() if now is None else now)
    body = {
        'classroom_id': classroom_id,
        'classroom_name': clean_name,
        'edition': 'edu_classroom_seat',
        'expires_at': ts + days * 86400,
        'institution_domain': academic['domain'],
        'issued_at': ts,
        'max_seats': seats,
        'schema': 1,
        'teacher_email_sha256': academic['email_sha256'],
    }
    encoded = json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')
    sig = hmac.new(secret.encode('utf8'), encoded, hashlib.sha256).hexdigest()
    return {'invite': body, 'signature_hmac_sha256': sig}


def verify_classroom_invite(record: dict[str, Any], secret: str, now: int | None = None) -> dict[str, Any]:
    """Verify an HMAC-signed teacher classroom invite and enforce hard seat/expiry caps."""
    ts = int(time.time() if now is None else now)
    if not isinstance(record, dict) or not isinstance(record.get('invite'), dict):
        raise EntitlementDenied('Invalid classroom invite envelope')
    sig = record.get('signature_hmac_sha256')
    if not isinstance(sig, str) or not re.fullmatch(r'[a-f0-9]{64}', sig):
        raise EntitlementDenied('Invalid classroom invite signature format')
    body = record['invite']
    encoded = json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')
    expected = hmac.new(secret.encode('utf8'), encoded, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise EntitlementDenied('Invalid classroom invite signature')
    if body.get('edition') != 'edu_classroom_seat':
        raise EntitlementDenied('Invalid classroom invite edition')
    seats = int(body.get('max_seats', 0))
    if not 1 <= seats <= MAX_CLASSROOM_SEATS:
        raise EntitlementDenied('Classroom invite exceeds allowed seat cap')
    expires_at = int(body.get('expires_at', 0))
    if expires_at <= ts:
        raise EntitlementDenied('Classroom invite expired; request a new semester invite from your teacher')
    return dict(body)


def canonical_student_key(student_id: str) -> str:
    """Normalize student identifier/email to block +alias and dot-trick seat duplication."""
    clean = str(student_id or '').strip().lower()
    if not clean or len(clean) > 128 or any(c.isspace() for c in clean):
        raise EntitlementDenied('Invalid student_id')
    if '@' in clean:
        local, domain = clean.rsplit('@', 1)
        local = local.split('+', 1)[0].replace('.', '')
        return f'{local}@{domain}'
    return clean


def _strip_trailing_digits(value: str) -> str:
    base = value.split('@', 1)[0]
    return re.sub(r'[._\-0-9]+$', '', base) or base


def _check_similarity_abuse(existing_keys: list[str], candidate_key: str) -> None:
    """Detect synthetic burst accounts (e.g. aluno1/aluno2/aluno3 or >=0.88 near-identical local-parts)."""
    cand_local = candidate_key.split('@', 1)[0]
    cand_stem = _strip_trailing_digits(candidate_key)
    same_stem = 0
    very_similar = 0
    for key in existing_keys:
        if key == candidate_key:
            continue
        other_local = key.split('@', 1)[0]
        if len(cand_stem) >= 3 and _strip_trailing_digits(key) == cand_stem:
            same_stem += 1
        elif len(cand_local) >= 5 and difflib.SequenceMatcher(None, cand_local, other_local).ratio() >= 0.88:
            very_similar += 1
    if same_stem >= 3 or very_similar >= 3:
        raise EntitlementDenied(
            'Anti-abuse guard: suspicious sequential or near-duplicate student identities detected'
        )


class ClassroomSeatStore:
    """Local WAL SQLite store enforcing teacher classroom seat limits (<=30), anti-abuse, presence, and revocations."""

    def __init__(self, db_path: Path):
        self.db_path = no_links(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn:
            conn.execute('PRAGMA journal_mode=WAL')
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS classroom_revocations(
                    classroom_id TEXT PRIMARY KEY,
                    revoked_at INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS classroom_meta(
                    classroom_id TEXT PRIMARY KEY,
                    classroom_name TEXT NOT NULL,
                    teacher_email_sha256 TEXT NOT NULL,
                    institution_domain TEXT NOT NULL,
                    workspace_folder TEXT,
                    max_seats INTEGER NOT NULL DEFAULT 30,
                    updated_at INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS classroom_seats(
                    classroom_id TEXT NOT NULL,
                    student_id TEXT NOT NULL,
                    display_label TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    redeemed_at INTEGER NOT NULL,
                    last_seen_at INTEGER NOT NULL DEFAULT 0,
                    expires_at INTEGER NOT NULL,
                    revoked_at INTEGER,
                    rejoin_count INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(classroom_id, student_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS classroom_churn_log(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    classroom_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    student_id TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS classroom_announcements(
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    classroom_id TEXT NOT NULL,
                    author_label TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS classroom_email_invites(
                    classroom_id TEXT NOT NULL,
                    email_sha256 TEXT NOT NULL,
                    email_masked TEXT NOT NULL,
                    invite_code TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at INTEGER NOT NULL,
                    PRIMARY KEY(classroom_id, email_sha256)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS classroom_mode_state(
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    classroom_id TEXT NOT NULL DEFAULT '',
                    classroom_name TEXT NOT NULL DEFAULT '',
                    invite_code TEXT NOT NULL DEFAULT '',
                    student_handle TEXT NOT NULL DEFAULT '',
                    workspace_folder TEXT,
                    policy_mode TEXT NOT NULL DEFAULT 'read_only',
                    block_destructive_exec INTEGER NOT NULL DEFAULT 1,
                    active INTEGER NOT NULL DEFAULT 0,
                    updated_at INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            # Safe schema migration for existing v1.2.0 SQLite files
            cols = {r[1] for r in conn.execute('PRAGMA table_info(classroom_seats)').fetchall()}
            for col_name, col_def in (
                ('display_label', "TEXT NOT NULL DEFAULT ''"),
                ('status', "TEXT NOT NULL DEFAULT 'active'"),
                ('last_seen_at', 'INTEGER NOT NULL DEFAULT 0'),
                ('revoked_at', 'INTEGER'),
                ('rejoin_count', 'INTEGER NOT NULL DEFAULT 0'),
            ):
                if col_name not in cols:
                    conn.execute(f'ALTER TABLE classroom_seats ADD COLUMN {col_name} {col_def}')
            conn.commit()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10, isolation_level=None)
        conn.execute('PRAGMA busy_timeout=10000')
        return conn

    def save_classroom_meta(
        self,
        *,
        classroom_id: str,
        classroom_name: str,
        teacher_email: str,
        workspace_folder: str | Path | None = None,
        max_seats: int = MAX_CLASSROOM_SEATS,
        now: int | None = None,
    ) -> dict[str, Any]:
        academic = verify_academic_email(teacher_email)
        if not academic['eligible']:
            raise EntitlementDenied('Verified institutional teacher email required')
        if not re.fullmatch(r'[A-Za-z0-9_-]{4,48}', str(classroom_id or '')):
            raise EntitlementDenied('Invalid classroom_id')
        clean_name = str(classroom_name or '').strip()
        if not clean_name or len(clean_name) > 80:
            raise EntitlementDenied('Invalid classroom_name')
        seats = int(max_seats)
        if not 1 <= seats <= 500:
            raise EntitlementDenied('Classroom seat limit must be 1..500')
        resolved_ws: str | None = None
        if workspace_folder:
            resolved_ws = str(validate_project_root(Path(workspace_folder), owner_mode=False))
        ts = int(time.time() if now is None else now)
        with closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO classroom_meta(classroom_id, classroom_name, teacher_email_sha256, institution_domain, workspace_folder, max_seats, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(classroom_id) DO UPDATE SET
                  classroom_name=excluded.classroom_name,
                  workspace_folder=excluded.workspace_folder,
                  max_seats=excluded.max_seats,
                  updated_at=excluded.updated_at
                """,
                (classroom_id, clean_name, academic['email_sha256'], academic['domain'], resolved_ws, seats, ts),
            )
            conn.commit()
        return {
            'classroom_id': classroom_id,
            'classroom_name': clean_name,
            'institution_domain': academic['domain'],
            'workspace_folder': resolved_ws,
            'max_seats': seats,
            'updated_at': ts,
        }

    def revoke_classroom(self, classroom_id: str, now: int | None = None) -> None:
        ts = int(time.time() if now is None else now)
        with closing(self._connect()) as conn:
            conn.execute(
                'INSERT OR REPLACE INTO classroom_revocations(classroom_id, revoked_at) VALUES (?, ?)',
                (classroom_id, ts),
            )
            conn.commit()

    def queue_email_invites(
        self,
        *,
        classroom_id: str,
        emails: list[str],
        max_seats: int,
        invite_prefix: str = 'NX-TURMA',
        now: int | None = None,
    ) -> dict[str, Any]:
        """Validate and store plan-limited email invites with individual access codes."""
        if not re.fullmatch(r'[A-Za-z0-9_-]{4,48}', str(classroom_id or '')):
            raise EntitlementDenied('Invalid classroom_id')
        limit = max(1, min(500, int(max_seats)))
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in (emails or []):
            em = str(raw or '').strip().lower()
            if not em:
                continue
            if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', em):
                raise EntitlementDenied(f'E-mail inválido na lista de convites: {em[:60]}')
            if em not in seen:
                seen.add(em)
                cleaned.append(em)
        if len(cleaned) > limit:
            raise EntitlementDenied(
                f'Limite do plano excedido: você tentou convidar {len(cleaned)} e-mails, mas seu plano ativo permite até {limit} alunos.'
            )
        ts = int(time.time() if now is None else now)
        created_invites: list[dict[str, str]] = []
        with closing(self._connect()) as conn:
            existing_count = conn.execute(
                "SELECT COUNT(*) FROM classroom_email_invites WHERE classroom_id=? AND status!='revoked'",
                (classroom_id,),
            ).fetchone()[0]
            new_hashes = [hashlib.sha256(em.encode('utf-8')).hexdigest() for em in cleaned]
            already = 0
            for h in new_hashes:
                row = conn.execute(
                    "SELECT 1 FROM classroom_email_invites WHERE classroom_id=? AND email_sha256=? AND status!='revoked'",
                    (classroom_id, h),
                ).fetchone()
                if row:
                    already += 1
            if existing_count + (len(cleaned) - already) > limit:
                raise EntitlementDenied(
                    f'Limite do plano atingido ({existing_count}/{limit} convites já emitidos nesta turma).'
                )
            for em, h in zip(cleaned, new_hashes):
                local, dom = em.split('@', 1)
                masked = (local[:3] + '***@' + dom) if len(local) > 3 else (local[:1] + '***@' + dom)
                code = f'{invite_prefix}-{classroom_id[:6].upper()}-{h[:6].upper()}'
                conn.execute(
                    """
                    INSERT INTO classroom_email_invites(classroom_id, email_sha256, email_masked, invite_code, status, created_at)
                    VALUES (?, ?, ?, ?, 'pending', ?)
                    ON CONFLICT(classroom_id, email_sha256) DO UPDATE SET status='pending', invite_code=excluded.invite_code, created_at=excluded.created_at
                    """,
                    (classroom_id, h, masked, code, ts),
                )
                created_invites.append({'email': em, 'email_masked': masked, 'invite_code': code})
            total_now = conn.execute(
                "SELECT COUNT(*) FROM classroom_email_invites WHERE classroom_id=? AND status!='revoked'",
                (classroom_id,),
            ).fetchone()[0]
            conn.commit()
        return {
            'classroom_id': classroom_id,
            'max_seats': limit,
            'sent_count': len(created_invites),
            'total_invited': int(total_now),
            'invites': created_invites,
        }

    def join_classroom_by_code(
        self,
        *,
        invite_code: str,
        student_handle: str = 'Aluno Convidado',
        workspace_folder: str | None = None,
        policy_mode: str = 'read_only',
        now: int | None = None,
    ) -> dict[str, Any]:
        code = str(invite_code or '').strip().upper()
        if not re.fullmatch(r'[A-Z0-9_-]{6,64}', code):
            raise EntitlementDenied('Código de turma inválido. Use o código recebido no convite (ex: NX-TURMA-XXXXXX).')
        mode = 'read_write' if str(policy_mode or '').strip().lower() == 'read_write' else 'read_only'
        handle = str(student_handle or 'Aluno Convidado').strip()[:80] or 'Aluno Convidado'
        ts = int(time.time() if now is None else now)
        cid = code
        cname = f'Turma {code}'
        ws = workspace_folder
        with closing(self._connect()) as conn:
            inv_row = conn.execute(
                'SELECT classroom_id FROM classroom_email_invites WHERE invite_code=? LIMIT 1',
                (code,),
            ).fetchone()
            if inv_row:
                cid = str(inv_row[0])
                conn.execute(
                    "UPDATE classroom_email_invites SET status='joined' WHERE invite_code=?",
                    (code,),
                )
            meta = conn.execute(
                'SELECT classroom_name, workspace_folder FROM classroom_meta WHERE classroom_id=?',
                (cid,),
            ).fetchone()
            if meta:
                cname = str(meta[0])
                if not ws and meta[1]:
                    ws = str(meta[1])
            conn.execute(
                """
                INSERT INTO classroom_mode_state(id, classroom_id, classroom_name, invite_code, student_handle, workspace_folder, policy_mode, block_destructive_exec, active, updated_at)
                VALUES (1, ?, ?, ?, ?, ?, ?, 1, 1, ?)
                ON CONFLICT(id) DO UPDATE SET
                  classroom_id=excluded.classroom_id,
                  classroom_name=excluded.classroom_name,
                  invite_code=excluded.invite_code,
                  student_handle=excluded.student_handle,
                  workspace_folder=excluded.workspace_folder,
                  policy_mode=excluded.policy_mode,
                  block_destructive_exec=1,
                  active=1,
                  updated_at=excluded.updated_at
                """,
                (cid, cname, code, handle, ws, mode, ts),
            )
            conn.commit()
        return self.get_student_classroom_mode()

    def set_classroom_mode_active(self, active: bool, now: int | None = None) -> dict[str, Any]:
        ts = int(time.time() if now is None else now)
        with closing(self._connect()) as conn:
            row = conn.execute('SELECT invite_code FROM classroom_mode_state WHERE id=1').fetchone()
            if not row or not row[0]:
                raise EntitlementDenied('Nenhuma turma vinculada ainda. Cole o código da turma primeiro.')
            conn.execute(
                'UPDATE classroom_mode_state SET active=?, updated_at=? WHERE id=1',
                (1 if active else 0, ts),
            )
            conn.commit()
        return self.get_student_classroom_mode()

    def get_student_classroom_mode(self) -> dict[str, Any]:
        with closing(self._connect()) as conn:
            row = conn.execute(
                'SELECT classroom_id, classroom_name, invite_code, student_handle, workspace_folder, policy_mode, block_destructive_exec, active, updated_at FROM classroom_mode_state WHERE id=1'
            ).fetchone()
            if not row or not row[2]:
                return {
                    'linked': False,
                    'active': False,
                    'classroom_id': '',
                    'classroom_name': '',
                    'invite_code': '',
                    'student_handle': '',
                    'workspace_folder': None,
                    'policy_mode': 'read_only',
                    'block_destructive_exec': True,
                    'announcements': [],
                }
            cid = str(row[0])
            anns = conn.execute(
                'SELECT author_label, message, created_at FROM classroom_announcements WHERE classroom_id=? ORDER BY id DESC LIMIT 10',
                (cid,),
            ).fetchall()
            return {
                'linked': True,
                'active': bool(row[7]),
                'classroom_id': cid,
                'classroom_name': str(row[1]),
                'invite_code': str(row[2]),
                'student_handle': str(row[3]),
                'workspace_folder': row[4],
                'policy_mode': str(row[5] or 'read_only'),
                'block_destructive_exec': bool(row[6]),
                'updated_at': int(row[8] or 0),
                'announcements': [{'author_label': a[0], 'message': a[1], 'created_at': int(a[2])} for a in anns],
            }

    def revoke_student(self, classroom_id: str, student_id: str, now: int | None = None) -> dict[str, Any]:
        ts = int(time.time() if now is None else now)
        key = canonical_student_key(student_id)
        with closing(self._connect()) as conn:
            conn.execute('BEGIN IMMEDIATE')
            try:
                churn_24h = conn.execute(
                    'SELECT COUNT(*) FROM classroom_churn_log WHERE classroom_id=? AND created_at > ?',
                    (classroom_id, ts - 86400),
                ).fetchone()[0]
                if int(churn_24h) >= MAX_CLASSROOM_CHURN_24H:
                    conn.rollback()
                    raise EntitlementDenied(
                        f'Anti-churn limit reached ({MAX_CLASSROOM_CHURN_24H} revocations per 24h); try again later'
                    )
                row = conn.execute(
                    'SELECT status FROM classroom_seats WHERE classroom_id=? AND student_id=?',
                    (classroom_id, key),
                ).fetchone()
                if row is None or row[0] == 'revoked':
                    conn.rollback()
                    raise EntitlementDenied('Active student seat not found in classroom')
                conn.execute(
                    "UPDATE classroom_seats SET status='revoked', revoked_at=? WHERE classroom_id=? AND student_id=?",
                    (ts, classroom_id, key),
                )
                conn.execute(
                    'INSERT INTO classroom_churn_log(classroom_id, action, student_id, created_at) VALUES (?, ?, ?, ?)',
                    (classroom_id, 'revoke', key, ts),
                )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return {'classroom_id': classroom_id, 'student_id': key, 'status': 'revoked', 'revoked_at': ts}

    def heartbeat_seat(self, classroom_id: str, student_id: str, now: int | None = None) -> dict[str, Any]:
        ts = int(time.time() if now is None else now)
        key = canonical_student_key(student_id)
        with closing(self._connect()) as conn:
            cur = conn.execute(
                "UPDATE classroom_seats SET last_seen_at=? WHERE classroom_id=? AND student_id=? AND status='active' AND expires_at > ?",
                (ts, classroom_id, key, ts),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise EntitlementDenied('Active student seat not found for presence update')
        return {'classroom_id': classroom_id, 'student_id': key, 'online': True, 'last_seen_at': ts}

    def post_announcement(
        self, classroom_id: str, message: str, *, author_label: str = 'Professor', now: int | None = None
    ) -> dict[str, Any]:
        ts = int(time.time() if now is None else now)
        clean_msg = str(message or '').strip()
        if not clean_msg or len(clean_msg) > MAX_ANNOUNCEMENT_LEN:
            raise EntitlementDenied(f'Announcement must be 1..{MAX_ANNOUNCEMENT_LEN} characters')
        clean_author = str(author_label or 'Professor').strip()[:48] or 'Professor'
        with closing(self._connect()) as conn:
            cur = conn.execute(
                'INSERT INTO classroom_announcements(classroom_id, author_label, message, created_at) VALUES (?, ?, ?, ?)',
                (classroom_id, clean_author, clean_msg, ts),
            )
            conn.commit()
            ann_id = int(cur.lastrowid)
        return {'id': ann_id, 'classroom_id': classroom_id, 'author_label': clean_author, 'message': clean_msg, 'created_at': ts}

    def list_announcements(self, classroom_id: str, limit: int = 10) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 30))
        with closing(self._connect()) as conn:
            rows = conn.execute(
                'SELECT id, author_label, message, created_at FROM classroom_announcements WHERE classroom_id=? ORDER BY id DESC LIMIT ?',
                (classroom_id, safe_limit),
            ).fetchall()
        return [{'id': r[0], 'author_label': r[1], 'message': r[2], 'created_at': r[3]} for r in rows]

    def list_classroom_members(self, classroom_id: str, now: int | None = None) -> list[dict[str, Any]]:
        ts = int(time.time() if now is None else now)
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT student_id, display_label, status, redeemed_at, last_seen_at, expires_at, revoked_at, rejoin_count
                FROM classroom_seats
                WHERE classroom_id=?
                ORDER BY redeemed_at ASC
                """,
                (classroom_id,),
            ).fetchall()
        items = []
        for sid, label, st, redeemed, seen, exp, rev, rejoins in rows:
            is_active = (st == 'active') and (exp > ts)
            online = is_active and seen > 0 and (ts - seen) <= ONLINE_PRESENCE_WINDOW_SECONDS
            items.append({
                'student_id': sid,
                'display_label': label or sid,
                'status': 'active' if is_active else ('revoked' if st == 'revoked' else 'expired'),
                'online': online,
                'redeemed_at': redeemed,
                'last_seen_at': seen,
                'expires_at': exp,
                'revoked_at': rev,
                'rejoin_count': rejoins,
            })
        return items

    def get_classroom_overview(self, classroom_id: str, now: int | None = None) -> dict[str, Any]:
        ts = int(time.time() if now is None else now)
        with closing(self._connect()) as conn:
            meta = conn.execute(
                'SELECT classroom_name, institution_domain, workspace_folder, max_seats, updated_at FROM classroom_meta WHERE classroom_id=?',
                (classroom_id,),
            ).fetchone()
            rev = conn.execute(
                'SELECT revoked_at FROM classroom_revocations WHERE classroom_id=?',
                (classroom_id,),
            ).fetchone()
            churn_24h = conn.execute(
                'SELECT COUNT(*) FROM classroom_churn_log WHERE classroom_id=? AND created_at > ?',
                (classroom_id, ts - 86400),
            ).fetchone()[0]
        members = self.list_classroom_members(classroom_id, now=ts)
        active = [m for m in members if m['status'] == 'active']
        online = [m for m in active if m['online']]
        return {
            'classroom_id': classroom_id,
            'classroom_name': meta[0] if meta else classroom_id,
            'institution_domain': meta[1] if meta else None,
            'workspace_folder': meta[2] if meta else None,
            'max_seats': int(meta[3]) if meta else MAX_CLASSROOM_SEATS,
            'revoked': rev is not None,
            'active_seats': len(active),
            'online_count': len(online),
            'offline_count': len(active) - len(online),
            'churn_24h': int(churn_24h),
            'max_churn_24h': MAX_CLASSROOM_CHURN_24H,
            'members': members,
            'announcements': self.list_announcements(classroom_id),
        }

    def redeem_invite(
        self,
        invite_record: dict[str, Any],
        student_id: str,
        secret: str,
        *,
        display_label: str = '',
        now: int | None = None,
    ) -> dict[str, Any]:
        ts = int(time.time() if now is None else now)
        clean_student = canonical_student_key(student_id)
        label = str(display_label or student_id or '').strip()[:64]
        invite = verify_classroom_invite(invite_record, secret, now=ts)
        cid = invite['classroom_id']
        max_seats = int(invite['max_seats'])
        expires_at = int(invite['expires_at'])

        with closing(self._connect()) as conn:
            conn.execute('BEGIN IMMEDIATE')
            try:
                rev = conn.execute(
                    'SELECT revoked_at FROM classroom_revocations WHERE classroom_id=?',
                    (cid,),
                ).fetchone()
                if rev is not None:
                    conn.rollback()
                    raise EntitlementDenied('Classroom has been revoked by teacher')

                existing = conn.execute(
                    'SELECT status, revoked_at, rejoin_count FROM classroom_seats WHERE classroom_id=? AND student_id=?',
                    (cid, clean_student),
                ).fetchone()

                if existing is None:
                    existing_keys = [
                        r[0]
                        for r in conn.execute(
                            'SELECT student_id FROM classroom_seats WHERE classroom_id=?',
                            (cid,),
                        ).fetchall()
                    ]
                    _check_similarity_abuse(existing_keys, clean_student)
                    count_row = conn.execute(
                        "SELECT COUNT(*) FROM classroom_seats WHERE classroom_id=? AND status='active' AND expires_at > ?",
                        (cid, ts),
                    ).fetchone()
                    active_seats = int(count_row[0]) if count_row else 0
                    if active_seats >= max_seats:
                        conn.rollback()
                        raise EntitlementDenied(f'Classroom seat limit reached ({max_seats}/{max_seats})')
                    conn.execute(
                        """
                        INSERT INTO classroom_seats(classroom_id, student_id, display_label, status, redeemed_at, last_seen_at, expires_at, rejoin_count)
                        VALUES (?, ?, ?, 'active', ?, ?, ?, 0)
                        """,
                        (cid, clean_student, label, ts, ts, expires_at),
                    )
                    active_seats += 1
                else:
                    ex_status, ex_revoked_at, ex_rejoins = existing
                    if ex_status == 'revoked':
                        if ex_revoked_at and (ts - int(ex_revoked_at)) < STUDENT_REJOIN_COOLDOWN_SECONDS:
                            conn.rollback()
                            raise EntitlementDenied('Anti-churn cooldown: revoked student must wait 24h before rejoining')
                        if int(ex_rejoins) >= MAX_STUDENT_REJOINS_PER_SEMESTER:
                            conn.rollback()
                            raise EntitlementDenied('Anti-churn limit: maximum semester rejoins reached for this student')
                        count_row = conn.execute(
                            "SELECT COUNT(*) FROM classroom_seats WHERE classroom_id=? AND status='active' AND expires_at > ?",
                            (cid, ts),
                        ).fetchone()
                        active_seats = int(count_row[0]) if count_row else 0
                        if active_seats >= max_seats:
                            conn.rollback()
                            raise EntitlementDenied(f'Classroom seat limit reached ({max_seats}/{max_seats})')
                        conn.execute(
                            """
                            UPDATE classroom_seats
                            SET status='active', last_seen_at=?, expires_at=?, revoked_at=NULL, rejoin_count=rejoin_count+1
                            WHERE classroom_id=? AND student_id=?
                            """,
                            (ts, expires_at, cid, clean_student),
                        )
                        active_seats += 1
                    else:
                        conn.execute(
                            'UPDATE classroom_seats SET last_seen_at=? WHERE classroom_id=? AND student_id=?',
                            (ts, cid, clean_student),
                        )
                        count_row = conn.execute(
                            "SELECT COUNT(*) FROM classroom_seats WHERE classroom_id=? AND status='active' AND expires_at > ?",
                            (cid, ts),
                        ).fetchone()
                        active_seats = int(count_row[0]) if count_row else 1
                conn.commit()
            except Exception:
                conn.rollback()
                raise

        lic = sign_commercial_license(
            {
                'account_id': f'classroom:{cid}:{clean_student}',
                'edition': 'edu_classroom_seat',
                'expires_at': expires_at,
                'issued_at': ts,
                'market': 'BR',
                'trial': False,
                'classroom_id': cid,
                'institution_domain': invite['institution_domain'],
            },
            secret,
        )
        return {
            'classroom_id': cid,
            'active_seats': active_seats,
            'max_seats': max_seats,
            'license_record': lic,
        }


def sign_commercial_license(payload: dict[str, Any], secret: str) -> dict[str, Any]:
    """Create a deterministic HMAC-SHA256 signed license token for Pro/Edu/Ultra/Business."""
    if not isinstance(secret, str) or len(secret) < 16:
        raise EntitlementDenied('Strong signing secret required')
    plan = payload.get('edition')
    if plan not in LICENSED_EDITIONS:
        raise EntitlementDenied(f'License edition must be one of {", ".join(LICENSED_EDITIONS)}')
    body = {
        'account_id': str(payload['account_id']),
        'edition': plan,
        'expires_at': int(payload['expires_at']),
        'issued_at': int(payload.get('issued_at', time.time())),
        'market': str(payload.get('market', 'BR')),
        'schema': 1,
        'trial': bool(payload.get('trial', False)),
    }
    if payload.get('institution_domain'):
        body['institution_domain'] = str(payload['institution_domain'])
    if payload.get('classroom_id'):
        body['classroom_id'] = str(payload['classroom_id'])
    if payload.get('edu_discount_applied'):
        body['edu_discount_applied'] = True
    if payload.get('cancel_at_period_end'):
        body['cancel_at_period_end'] = True
        body['auto_renew'] = False
    if payload.get('canceled_at'):
        body['canceled_at'] = int(payload['canceled_at'])
    if payload.get('cancel_reason'):
        body['cancel_reason'] = str(payload['cancel_reason'])[:240]
    encoded = json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')
    sig = hmac.new(secret.encode('utf8'), encoded, hashlib.sha256).hexdigest()
    return {'license': body, 'signature_hmac_sha256': sig}


def verify_commercial_license(record: dict[str, Any], secret: str, now: int | None = None) -> dict[str, Any]:
    """Verify HMAC signature and expiry. Expired licenses automatically downgrade to local_free."""
    ts = int(time.time() if now is None else now)
    if not isinstance(record, dict) or not isinstance(record.get('license'), dict):
        raise EntitlementDenied('Invalid license envelope')
    body = record['license']
    if record.get('signature_ed25519'):
        # Asymmetric license issued by the Nexus license server: only the public key ships in the app.
        from nexus_plan import signed
        if not signed(record):
            raise EntitlementDenied('Invalid license signature')
    else:
        sig = record.get('signature_hmac_sha256')
        if not isinstance(sig, str) or not re.fullmatch(r'[a-f0-9]{64}', sig):
            raise EntitlementDenied('Invalid license signature format')
        encoded = json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')
        expected = hmac.new(secret.encode('utf8'), encoded, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig):
            raise EntitlementDenied('Invalid license signature')
    edition = body.get('edition')
    if edition not in LICENSED_EDITIONS:
        raise EntitlementDenied('Unsupported license edition')
    expires_at = int(body.get('expires_at', 0))
    if expires_at <= ts:
        return {
            'edition': 'local_free',
            'downgraded_from': edition,
            'account_id': body.get('account_id', 'free-local'),
            'expired': True,
            'expires_at': expires_at,
        }
    return {
        'edition': edition,
        'downgraded_from': None,
        'account_id': str(body.get('account_id', 'licensed-user')),
        'expired': False,
        'expires_at': expires_at,
        'trial': bool(body.get('trial', False)),
        'market': str(body.get('market', 'BR')),
        'institution_domain': body.get('institution_domain'),
        'classroom_id': body.get('classroom_id'),
        'edu_discount_applied': bool(body.get('edu_discount_applied', False)),
        'cancel_at_period_end': bool(body.get('cancel_at_period_end', False)),
        'auto_renew': not bool(body.get('cancel_at_period_end', False)),
        'canceled_at': body.get('canceled_at'),
        'addons': body.get('addons') if isinstance(body.get('addons'), dict) else {},
    }


def verify_account_bound_license(
    record: dict[str, Any],
    secret: str,
    *,
    active_account_email: str,
    clock_hwm: int = 0,
    now: int | None = None,
) -> dict[str, Any]:
    """Verify server-signed license bound to an authenticated account with monotonic clock anti-rollback & 72h offline grace."""
    local_ts = int(time.time() if now is None else now)
    t_eff = max(local_ts, int(clock_hwm or 0))
    if not isinstance(record, dict) or not isinstance(record.get('license'), dict):
        raise EntitlementDenied('Invalid license envelope')
    sig = record.get('signature_hmac_sha256')
    if not isinstance(sig, str) or not re.fullmatch(r'[a-f0-9]{64}', sig):
        raise EntitlementDenied('Invalid license signature format')
    body = record['license']
    encoded = json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')
    expected = hmac.new(secret.encode('utf8'), encoded, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, sig):
        raise EntitlementDenied('Invalid license signature')
    edition = body.get('edition')
    if edition not in LICENSED_EDITIONS:
        raise EntitlementDenied('Unsupported license edition')

    # Account binding: refuse license copied to another user's account
    expected_email_hash = str(body.get('account_email_sha256') or '').strip().lower()
    if expected_email_hash:
        clean_email = str(active_account_email or '').strip().lower()
        actual_hash = hashlib.sha256(clean_email.encode('utf8')).hexdigest() if clean_email else ''
        if not actual_hash or not hmac.compare_digest(expected_email_hash, actual_hash):
            raise EntitlementDenied('License is bound to a different authenticated account')

    expires_at = int(body.get('expires_at', 0))
    offline_grace_until = int(body.get('offline_grace_until') or expires_at)
    if t_eff >= expires_at:
        return {
            'edition': 'local_free',
            'downgraded_from': edition,
            'expired': True,
            'offline_grace_expired': False,
            'effective_ts': t_eff,
        }
    if t_eff >= offline_grace_until:
        return {
            'edition': 'local_free',
            'downgraded_from': edition,
            'expired': False,
            'offline_grace_expired': True,
            'effective_ts': t_eff,
        }
    return {
        'edition': edition,
        'downgraded_from': None,
        'expired': False,
        'offline_grace_expired': False,
        'expires_at': expires_at,
        'offline_grace_until': offline_grace_until,
        'payment_id': body.get('payment_id'),
        'effective_ts': t_eff,
    }


def grant_owner_policy(
    policy_file: Path,
    roots: list[str | Path],
    *,
    scopes: list[str] | None = None,
    rolling_daily_hours: int = 24,
    allow_process_exec: bool = True,
    pause_marker: str | Path | None = None,
    now: int | None = None,
) -> dict[str, Any]:
    """Create or refresh an owner-local full policy with rolling 24h daily persistence."""
    if not roots:
        raise EntitlementDenied('At least one authorized root folder is required')
    resolved_roots: list[str] = []
    for item in roots:
        resolved = str(validate_project_root(Path(item), owner_mode=True))
        if resolved not in resolved_roots:
            resolved_roots.append(resolved)
    valid_scopes = sorted(set(scopes or ['read', 'write', 'exec', 'screen']))
    if any(s not in ('read', 'write', 'exec', 'screen') for s in valid_scopes):
        raise EntitlementDenied('Invalid owner scopes')
    if not 0 <= int(rolling_daily_hours) <= 168:
        raise EntitlementDenied('rolling_daily_hours must be 0..168 (0 = persistent owner connection)')
    ts = int(time.time() if now is None else now)
    rh = int(rolling_daily_hours)
    payload = {
        'schema': 2,
        'edition': 'owner_full',
        'grant': uuid.uuid4().hex,
        'revoked': False,
        'roots': resolved_roots,
        'scopes': valid_scopes,
        'allow_process_exec': bool(allow_process_exec),
        'rolling_daily_hours': rh,
        'granted_at': ts,
        'last_used_at': ts,
        'expires_at': None if rh == 0 else ts + rh * 3600,
        'pause_marker': str(Path(pause_marker)) if pause_marker else None,
        'telemetry': 'activation_ping_only',
    }
    _atomic_write_json(policy_file, payload)
    return payload


def revoke_owner_policy(policy_file: Path) -> None:
    policy_file = no_links(policy_file)
    if policy_file.exists():
        _atomic_write_json(
            policy_file,
            {
                'schema': 2,
                'edition': 'owner_full',
                'revoked': True,
                'revoked_at': int(time.time()),
                'roots': [],
                'scopes': [],
            },
        )


class PolicyContext:
    """Resolved, validated runtime authorization state for a single tool call."""

    def __init__(
        self,
        *,
        edition: str,
        account_id: str,
        grant_token: str,
        roots: list[Path],
        scopes: frozenset[str],
        allow_process_exec: bool,
        rolling_daily_hours: int | None,
        expires_at: int | None,
        policy_file: Path,
        downgraded_from: str | None = None,
        boosters: tuple[str, ...] | list[str] | frozenset[str] = (),
        trial_active: bool = False,
        extra_action_packs: int = 0,
    ):
        self.edition = edition
        self.extra_action_packs = int(extra_action_packs)
        self.account_id = account_id
        self.grant_token = grant_token
        self.roots = roots
        self.scopes = scopes
        self.allow_process_exec = allow_process_exec
        self.rolling_daily_hours = rolling_daily_hours
        self.expires_at = expires_at
        self.policy_file = policy_file
        self.downgraded_from = downgraded_from
        self.boosters = frozenset(boosters or ())
        self.trial_active = bool(trial_active)

    @property
    def is_owner(self) -> bool:
        return self.edition == 'owner_full'

    def has_booster(self, booster_id: str) -> bool:
        """Paid Booster add-ons:
        - Owner: unrestricted.
        - Free trial: unlocked for ALL users (personal, corporate, education).
        - After trial: basic tiers (`local_free`, `essential`, `business_free`) are ineligible;
          eligible tiers (`pro`, `ultra`, `edu_*`, `business*`) must hold the paid booster add-on (0% discount).
        """
        if self.is_owner:
            return True
        if self.trial_active:
            return True
        if self.edition in ('local_free', 'essential', 'business_free'):
            return False
        return booster_id in self.boosters

    @property
    def write_allowed(self) -> bool:
        return 'write' in self.scopes and self.edition in ELEVATED_EDITIONS

    @property
    def exec_allowed(self) -> bool:
        return self.allow_process_exec and 'exec' in self.scopes and self.edition in ELEVATED_EDITIONS

    @property
    def screen_allowed(self) -> bool:
        return 'screen' in self.scopes and self.edition in ELEVATED_EDITIONS

    @property
    def monthly_limit(self) -> int | None:
        base = COMMERCIAL_PLANS[self.edition]['monthly_operations']
        if not base or not self.extra_action_packs:
            return base
        lim = PLAN_ADDON_AND_MESH_LIMITS[self.edition]
        packs = min(self.extra_action_packs, int(lim['max_extra_action_packs']))
        return max(base, min(base + packs * 100_000, int(lim['hard_monthly_ceiling'])))


def _server_license(license_file: Path, record: dict[str, Any], now: int) -> dict[str, Any]:
    """License from the license server: valid only on a PC that the main PC authorized."""
    from nexus_plan import receipt_ok
    lic = verify_commercial_license(record, '', now=now)
    if not lic.get('expired') and not receipt_ok(Path(license_file).parent, lic['account_id'], now):
        raise EntitlementDenied('This PC is not authorized for this license')
    return lic


def _paid_extras(lic: dict[str, Any]) -> dict[str, Any]:
    addons = lic.get('addons') or {}
    return {'boosters': ('remote_form_booster',) if addons.get('booster_turbo_forms') else (), 'extra_action_packs': int(addons.get('extra_actions') or 0)}


def resolve_policy(
    policy_file: Path,
    *,
    license_file: Path | None = None,
    license_secret: str | None = None,
    touch_rolling: bool = False,
    now: int | None = None,
) -> PolicyContext:
    """Resolve either v1 Free access.json or v2 owner/commercial policy with rolling renewal."""
    from nexus_plan import read_file
    ts = int(time.time() if now is None else now)
    p = no_links(policy_file)
    if not p.is_file() or p.stat().st_size > 32768:
        raise EntitlementDenied('Local owner permission required')
    try:
        raw = json.loads(p.read_text(encoding='utf8'))
    except (OSError, ValueError) as exc:
        raise EntitlementDenied('Invalid policy file') from exc
    if not isinstance(raw, dict):
        raise EntitlementDenied('Invalid policy record')
    if raw.get('revoked') is True:
        raise EntitlementDenied('Local owner permission revoked')

    pause_marker = raw.get('pause_marker')
    if isinstance(pause_marker, str) and pause_marker:
        if Path(pause_marker).exists():
            raise EntitlementDenied('Nexus Remote is paused locally (STOP_AGENT present)')

    grant_token = raw.get('grant')
    if not isinstance(grant_token, str) or not re.fullmatch(r'[a-f0-9]{32}', grant_token):
        raise EntitlementDenied('Invalid authorization grant token')

    # Schema v1 legacy Free access.json: {'root': '...', 'grant': '<32hex>', 'granted_at': ...}
    if raw.get('schema', 1) == 1 and 'root' in raw:
        edition = 'local_free'
        account_id = 'local-free-owner'
        downgraded_from = None
        extras: dict[str, Any] = {}
        if license_file and license_file.is_file() and license_file.stat().st_size < 16384:
            try:
                _rec1 = json.loads(read_file(no_links(license_file)))
                if isinstance(_rec1, dict) and (_rec1.get('signature_ed25519') or license_secret):
                    lic = _server_license(license_file, _rec1, ts) if _rec1.get('signature_ed25519') else verify_commercial_license(_rec1, license_secret or '', now=ts)
                    edition = lic['edition']
                    extras = _paid_extras(lic)
                    account_id = lic['account_id']
                    downgraded_from = lic.get('downgraded_from')
            except Exception:
                edition = 'local_free'
        root = validate_project_root(Path(raw['root']), owner_mode=False)
        scopes = frozenset(('read', 'write', 'exec')) if edition in LICENSED_EDITIONS else frozenset(('read',))
        if edition in LICENSED_EDITIONS and edition != 'essential':
            scopes = frozenset(set(scopes) | {'screen'})
        return PolicyContext(
            edition=edition,
            account_id=account_id,
            grant_token=grant_token,
            roots=[root],
            scopes=scopes,
            allow_process_exec=edition in LICENSED_EDITIONS,
            rolling_daily_hours=None,
            expires_at=None,
            policy_file=p,
            downgraded_from=downgraded_from,
            **extras,
        )

    # Schema v2 owner_full or commercial multi-root policy
    edition = raw.get('edition', 'local_free')
    if edition not in EDITION_TIERS:
        raise EntitlementDenied('Unsupported edition in policy')
    account_id = str(raw.get('account_id', 'nexus-owner' if edition == 'owner_full' else 'local-user'))
    downgraded_from = None

    # External licensed editions must pass license signature check when secret provided
    if edition in LICENSED_EDITIONS and license_file and license_secret:
        if not license_file.is_file():
            downgraded_from = edition
            edition = 'local_free'
        else:
            lic = verify_commercial_license(json.loads(read_file(no_links(license_file))), license_secret, now=ts)
            edition = lic['edition']
            account_id = lic['account_id']
            downgraded_from = lic.get('downgraded_from')

    ed_upgraded = False
    extras = {'boosters': tuple(raw.get('boosters') or ())}
    if edition == 'local_free' and license_file is not None:
        try:
            _lf = Path(license_file)
            if _lf.is_file() and _lf.stat().st_size < 16384:
                _rec = json.loads(no_links(_lf).read_text(encoding='utf8'))
                if isinstance(_rec, dict) and _rec.get('signature_ed25519'):
                    _lic = _server_license(_lf, _rec, ts)
                    if _lic['edition'] in LICENSED_EDITIONS and not _lic.get('expired'):
                        edition = _lic['edition']
                        account_id = _lic['account_id']
                        extras = _paid_extras(_lic)
                        ed_upgraded = True
        except Exception:
            pass

    owner_mode = edition == 'owner_full'
    raw_roots = raw.get('roots')
    if not isinstance(raw_roots, list) or not raw_roots:
        raise EntitlementDenied('No authorized roots configured')
    roots = [validate_project_root(Path(r), owner_mode=owner_mode) for r in raw_roots]

    expires_at = raw.get('expires_at')
    rolling_hours = raw.get('rolling_daily_hours')
    # Owner persistent mode (rolling_daily_hours == 0): never expires from inactivity (still respects revoked/STOP_AGENT)
    if owner_mode and (rolling_hours == 0 or rolling_hours is None):
        expires_at = None
    elif isinstance(expires_at, int) and ts > expires_at:
        raise EntitlementDenied('Session expired; renew locally')

    # Rolling session persistence: auto-extends expires_at on use (owner or commercial 48h window)
    if touch_rolling and isinstance(rolling_hours, int) and 1 <= rolling_hours <= 168:
        new_expiry = ts + rolling_hours * 3600
        last_used = int(raw.get('last_used_at', 0))
        if ts - last_used >= 300 or (isinstance(expires_at, int) and expires_at - ts < 3600):
            updated = dict(raw)
            updated['last_used_at'] = ts
            updated['expires_at'] = new_expiry
            try:
                _atomic_write_json(p, updated)
                expires_at = new_expiry
            except OSError:
                pass

    raw_scopes = raw.get('scopes', ['read'])
    if not isinstance(raw_scopes, list) or not raw_scopes:
        raise EntitlementDenied('Invalid scopes')
    scopes = frozenset(s for s in raw_scopes if s in ('read', 'write', 'exec', 'screen'))
    if edition == 'local_free':
        scopes = frozenset(('read',))
    if ed_upgraded:
        _extra = {'read', 'write', 'exec'}
        if edition in ELEVATED_EDITIONS and edition != 'essential':
            _extra.add('screen')
        scopes = frozenset(set(scopes) | _extra)

    return PolicyContext(
        edition=edition,
        account_id=account_id,
        grant_token=grant_token,
        roots=roots,
        scopes=scopes,
        allow_process_exec=(bool(raw.get('allow_process_exec', False)) or ed_upgraded) and ('exec' in scopes) and edition != 'local_free',
        rolling_daily_hours=rolling_hours if isinstance(rolling_hours, int) else None,
        expires_at=expires_at if isinstance(expires_at, int) else None,
        policy_file=p,
        downgraded_from=downgraded_from,
        **extras,
        trial_active=bool(raw.get('trial_active', False)),
    )


PLAN_SEAT_LIMITS: dict[str, int] = {
    'local_free': 3,
    'essential': 5,
    'pro': 10,
    'ultra': 15,
    'edu_student': 5,
    'edu_teacher': 30,
    'edu_classroom_seat': 30,
    'edu_federal_institution': 100,
    'business_free': 5,
    'business': 15,
    'business_platinum': 50,
    'business_black': 200,
    'owner_full': 200,
}

_CLASSROOM_BLOCKED_CMD_PATTERNS: tuple[tuple[str, str], ...] = (
    (r'(?i)\brm\s+-[a-z]*r[a-z]*f\b', 'Comando destrutivo (rm -rf) bloqueado no Modo Turma'),
    (r'(?i)\b(del|erase)\s+/s\b|\brd\s+/s\b|\bformat\s+[a-z]:', 'Comando destrutivo Windows (del/rd/format) bloqueado no Modo Turma'),
    (r'(?i)powershell[^\n]*\s-(enc|encodedcommand)\b|\biex\s*\(|\binvoke-expression\b', 'Execução ofuscada / suspeita (PowerShell encoded/IEX) bloqueada no Modo Turma'),
    (r'(?i)\b(certutil\s+-urlcache|bitsadmin\s+/transfer|mshta\b|regsvr32\s+/s\s+/n)\b', 'Padrão de dropper/malware bloqueado no Modo Turma'),
    (r'(?i)(curl|wget|invoke-webrequest)[^\n]*\|\s*(sh|bash|powershell|iex)\b', 'Download + execução remota direta bloqueada no Modo Turma'),
    (r'(?i)(curl|invoke-restmethod)[^\n]*(-F\s|@|upload|exfil)[^\n]*(\.env|id_rsa|credentials|secret)', 'Tentativa de envio indevido de arquivo sensível bloqueada no Modo Turma'),
)


def get_seat_limit_for_edition(edition: str) -> int:
    """Return the automatic classroom/team invite seat limit for the active plan edition."""
    key = str(edition or 'local_free').strip().lower()
    return int(PLAN_SEAT_LIMITS.get(key, 30 if key.startswith('edu_') else 5))


def check_classroom_command_safety(command: str) -> tuple[bool, str]:
    """Inspect a command in Modo Turma and block destructive/malware/exfiltration patterns."""
    cmd = str(command or '')
    for pattern, reason in _CLASSROOM_BLOCKED_CMD_PATTERNS:
        if re.search(pattern, cmd):
            return False, reason
    return True, 'ok'


# C7: Hard Plan-Bound Limits for Booster/Turbo, Action Packs, Chained Mesh PCs & Monthly Ceiling (even on top tier)
PLAN_ADDON_AND_MESH_LIMITS: dict[str, dict[str, Any]] = {
    'local_free': {'booster_eligible': False, 'booster_monthly_cap': 0, 'max_extra_action_packs': 0, 'max_chained_pcs': 0, 'hard_monthly_ceiling': 15_000},
    'essential': {'booster_eligible': False, 'booster_monthly_cap': 0, 'max_extra_action_packs': 1, 'max_chained_pcs': 0, 'hard_monthly_ceiling': 160_000},
    'pro': {'booster_eligible': True, 'booster_monthly_cap': 25_000, 'max_extra_action_packs': 1, 'max_chained_pcs': 1, 'hard_monthly_ceiling': 200_000},
    'edu_student': {'booster_eligible': True, 'booster_monthly_cap': 25_000, 'max_extra_action_packs': 1, 'max_chained_pcs': 1, 'hard_monthly_ceiling': 200_000},
    'edu_teacher': {'booster_eligible': True, 'booster_monthly_cap': 40_000, 'max_extra_action_packs': 1, 'max_chained_pcs': 2, 'hard_monthly_ceiling': 200_000},
    'edu_classroom_seat': {'booster_eligible': False, 'booster_monthly_cap': 0, 'max_extra_action_packs': 0, 'max_chained_pcs': 0, 'hard_monthly_ceiling': 50_000},
    'edu_federal_institution': {'booster_eligible': True, 'booster_monthly_cap': 120_000, 'max_extra_action_packs': 2, 'max_chained_pcs': 4, 'hard_monthly_ceiling': 700_000},
    'ultra': {'booster_eligible': True, 'booster_monthly_cap': 90_000, 'max_extra_action_packs': 2, 'max_chained_pcs': 2, 'hard_monthly_ceiling': 550_000},
    'business_free': {'booster_eligible': False, 'booster_monthly_cap': 0, 'max_extra_action_packs': 0, 'max_chained_pcs': 0, 'hard_monthly_ceiling': 30_000},
    'business': {'booster_eligible': True, 'booster_monthly_cap': 150_000, 'max_extra_action_packs': 3, 'max_chained_pcs': 4, 'hard_monthly_ceiling': 800_000},
    'business_platinum': {'booster_eligible': True, 'booster_monthly_cap': 250_000, 'max_extra_action_packs': 4, 'max_chained_pcs': 8, 'hard_monthly_ceiling': 1_150_000},
    'business_black': {'booster_eligible': True, 'booster_monthly_cap': 450_000, 'max_extra_action_packs': 6, 'max_chained_pcs': 16, 'hard_monthly_ceiling': 1_800_000},
    'owner_full': {'booster_eligible': True, 'booster_monthly_cap': 2_500_000, 'max_extra_action_packs': 10, 'max_chained_pcs': 16, 'hard_monthly_ceiling': 5_000_000},
}


def get_plan_operational_limits(edition: str, *, trial_active: bool = False) -> dict[str, Any]:
    """Return strict plan limits for Booster/Turbo, extra action packs, chained PCs, and hard monthly ceiling."""
    key = str(edition or 'local_free').strip().lower()
    base = dict(PLAN_ADDON_AND_MESH_LIMITS.get(key, PLAN_ADDON_AND_MESH_LIMITS['local_free']))
    if trial_active and key == 'local_free':
        base.update({'booster_eligible': True, 'booster_monthly_cap': 5_000, 'hard_monthly_ceiling': AUTO_PRO_TRIAL_OPERATIONS})
    return base


def validate_addon_selection_for_edition(edition: str, addons: dict[str, int], *, trial_active: bool = False) -> dict[str, Any]:
    """Enforce C7 plan-bound add-on limits and anti-bypass ceiling server-side."""
    lim = get_plan_operational_limits(edition, trial_active=trial_active)
    booster = int(addons.get('booster_turbo_forms') or 0)
    packs = int(addons.get('extra_actions') or 0)
    pcs = int(addons.get('extra_pc') or 0)
    seats = int(addons.get('extra_seat') or 0)
    if any(x < 0 for x in (booster, packs, pcs, seats)):
        raise EntitlementDenied('Invalid negative add-on quantity')
    if booster > 0 and not lim['booster_eligible']:
        raise EntitlementDenied(f'Booster/Turbo indisponivel no plano {edition}; faca upgrade para Pro, Ultra ou Empresas.')
    if booster > 1:
        raise EntitlementDenied('Booster/Turbo permite no maximo 1 assinatura ativa por conta.')
    if packs > lim['max_extra_action_packs']:
        raise EntitlementDenied(f'Limite de pacotes extras excedido para o plano {edition} (maximo {lim["max_extra_action_packs"]}).')
    if pcs > lim['max_chained_pcs']:
        raise EntitlementDenied(f'Limite de PCs extras na malha excedido para o plano {edition} (maximo {lim["max_chained_pcs"]}).')
    if seats > 0 and not str(edition).startswith('business'):
        raise EntitlementDenied('Assentos corporativos extras exigem plano Empresas.')
    base_ops = COMMERCIAL_PLANS.get(edition, COMMERCIAL_PLANS['local_free']).get('monthly_operations') or lim['hard_monthly_ceiling']
    effective_ops = min(int(base_ops) + packs * 100_000, int(lim['hard_monthly_ceiling']))
    return {
        'edition': edition,
        'limits': lim,
        'effective_monthly_ceiling': effective_ops,
        'effective_max_chained_pcs': min(16, int(lim['max_chained_pcs'])),
    }


def cancel_commercial_license_at_period_end(
    record: dict[str, Any],
    secret: str,
    *,
    reason: str = '',
    now: int | None = None,
) -> dict[str, Any]:
    """C8: Cancel recurring renewal while preserving full paid plan access until `expires_at`, then auto-downgrade to Free with zero new charge."""
    ts = int(time.time() if now is None else now)
    verified = verify_commercial_license(record, secret, now=ts)
    if verified.get('expired') or verified.get('edition') == 'local_free':
        raise EntitlementDenied('Nenhuma assinatura paga ativa para cancelar (sua conta ja esta no plano Free sem cobranca).')
    body = dict(record['license'])
    body['cancel_at_period_end'] = True
    body['auto_renew'] = False
    body['canceled_at'] = ts
    if reason:
        body['cancel_reason'] = str(reason).strip()[:240]
    signed = sign_commercial_license(body, secret)
    return {
        'ok': True,
        'edition_active_until_expiry': body['edition'],
        'active_until_ts': int(body['expires_at']),
        'auto_renew': False,
        'cancel_at_period_end': True,
        'license_record': signed,
    }
