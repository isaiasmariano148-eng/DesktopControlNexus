"""Tests for account-bound server-signed license verification, clock anti-rollback, 72h offline grace & auto-downgrade."""
from __future__ import annotations

import hashlib
import hmac
import json
import tempfile
import unittest
from pathlib import Path

import nexus_entitlement as ent


def _make_signed(body: dict, secret: str) -> dict:
    encoded = json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')
    sig = hmac.new(secret.encode('utf8'), encoded, hashlib.sha256).hexdigest()
    return {'license': body, 'signature_hmac_sha256': sig}


class LicenseSyncAntiFraudTests(unittest.TestCase):
    SECRET = 'dcn-server-signing-secret-2026-test'

    def test_valid_account_bound_license_unlocks_and_blocks_copy_to_other_account(self) -> None:
        now = 1_800_000_000
        email = 'cliente@empresa.com.br'
        email_hash = hashlib.sha256(email.encode('utf8')).hexdigest()
        rec = _make_signed(
            {
                'edition': 'pro',
                'account_email_sha256': email_hash,
                'payment_id': 'pi_live_12345',
                'issued_at': now,
                'expires_at': now + 30 * 86400,
                'offline_grace_until': now + 72 * 3600,
            },
            self.SECRET,
        )

        # Matching account unlocks Pro
        ok = ent.verify_account_bound_license(rec, self.SECRET, active_account_email=email, clock_hwm=now, now=now + 60)
        self.assertEqual(ok['edition'], 'pro')
        self.assertFalse(ok['expired'])
        self.assertEqual(ok['payment_id'], 'pi_live_12345')

        # Copying license to another user's account fails closed
        with self.assertRaises(ent.EntitlementDenied):
            ent.verify_account_bound_license(rec, self.SECRET, active_account_email='outro@gmail.com', clock_hwm=now, now=now + 60)

        # Tampering with edition fails signature check
        tampered = json.loads(json.dumps(rec))
        tampered['license']['edition'] = 'business_black'
        with self.assertRaises(ent.EntitlementDenied):
            ent.verify_account_bound_license(tampered, self.SECRET, active_account_email=email, clock_hwm=now, now=now + 60)

    def test_clock_rollback_and_offline_grace_force_downgrade_to_free(self) -> None:
        now = 1_800_000_000
        email = 'cliente@empresa.com.br'
        email_hash = hashlib.sha256(email.encode('utf8')).hexdigest()
        rec = _make_signed(
            {
                'edition': 'ultra',
                'account_email_sha256': email_hash,
                'payment_id': 'pi_live_99999',
                'issued_at': now,
                'expires_at': now + 10 * 86400,
                'offline_grace_until': now + 72 * 3600,
            },
            self.SECRET,
        )

        # System clock rolled back behind expires_at, but clock_hwm is past expires_at -> auto-downgrade!
        exp = ent.verify_account_bound_license(
            rec,
            self.SECRET,
            active_account_email=email,
            clock_hwm=now + 11 * 86400,
            now=now + 100,
        )
        self.assertEqual(exp['edition'], 'local_free')
        self.assertTrue(exp['expired'])
        self.assertEqual(exp['downgraded_from'], 'ultra')

        # Exceeding 72h offline grace without online sync -> forces local_free until re-sync
        grace = ent.verify_account_bound_license(
            rec,
            self.SECRET,
            active_account_email=email,
            clock_hwm=now,
            now=now + 73 * 3600,
        )
        self.assertEqual(grace['edition'], 'local_free')
        self.assertTrue(grace['offline_grace_expired'])


if __name__ == '__main__':
    unittest.main()
