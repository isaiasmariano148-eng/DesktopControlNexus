"""Security & functional tests for Desktop Control Nexus v1.2.0 plans & Nexus Education."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path

import nexus_entitlement as ent


class EducationAndPlansV12Tests(unittest.TestCase):
    SECRET = 'nexus-v12-strong-hmac-secret-2026'

    def test_public_universities_and_ifs_eligible_while_consumer_and_spoof_blocked(self) -> None:
        valid_emails = [
            'joao.silva@ufrj.br',
            'maria@ufmg.br',
            'prof.carlos@usp.br',
            'ana@unicamp.br',
            'aluno@ifsp.edu.br',
            'docente@utfpr.edu.br',
            'estudante@unb.br',
            'pesquisador@fatec.sp.gov.br',
            'student@mit.edu',
            'researcher@ox.ac.uk',
        ]
        for email in valid_emails:
            res = ent.verify_academic_email(email)
            self.assertTrue(res['eligible'], f'Expected eligible: {email} -> {res}')
            self.assertTrue(res['pro_free_eligible'])
            self.assertEqual(res['ultra_discount_pct'], 30)
            self.assertEqual(len(res['email_sha256']), 64)

        blocked_emails = [
            'user@gmail.com',
            'user@hotmail.com',
            'user@outlook.com',
            'user@yahoo.com.br',
            'user@proton.me',
            'spoof@ufrj.br.evil.com',
            'spoof@edu.br.attacker.org',
            'generic@empresa-comercial.com.br',
        ]
        for email in blocked_emails:
            res = ent.verify_academic_email(email)
            self.assertFalse(res['eligible'], f'Expected blocked: {email} -> {res}')

        with self.assertRaises(ent.EntitlementDenied):
            ent.verify_academic_email('bad email@ufrj.br')
        with self.assertRaises(ent.EntitlementDenied):
            ent.verify_academic_email('no-at-sign.edu.br')

    def test_ultra_and_education_licenses_and_auto_downgrade_on_expiry(self) -> None:
        now = int(time.time())
        for edition in ('pro', 'edu_student', 'edu_teacher', 'ultra', 'business'):
            lic = ent.sign_commercial_license(
                {
                    'account_id': f'acct-{edition}',
                    'edition': edition,
                    'expires_at': now + 3600,
                    'issued_at': now,
                    'market': 'BR',
                    'institution_domain': 'ufrj.br' if edition.startswith('edu_') else None,
                    'edu_discount_applied': edition == 'ultra',
                },
                self.SECRET,
            )
            verified = ent.verify_commercial_license(lic, self.SECRET, now=now + 60)
            self.assertEqual(verified['edition'], edition)
            self.assertFalse(verified['expired'])

            expired = ent.verify_commercial_license(lic, self.SECRET, now=now + 7200)
            self.assertEqual(expired['edition'], 'local_free')
            self.assertEqual(expired['downgraded_from'], edition)
            self.assertTrue(expired['expired'])

    def test_teacher_classroom_canva_model_enforces_30_seat_cap_and_revocation(self) -> None:
        now = int(time.time())
        with self.assertRaises(ent.EntitlementDenied):
            ent.issue_classroom_invite(
                teacher_email='prof@gmail.com',
                classroom_id='turma_01',
                classroom_name='Algoritmos',
                secret=self.SECRET,
            )
        with self.assertRaises(ent.EntitlementDenied):
            ent.issue_classroom_invite(
                teacher_email='prof@ufmg.br',
                classroom_id='turma_01',
                classroom_name='Algoritmos',
                secret=self.SECRET,
                max_seats=31,
            )
        with self.assertRaises(ent.EntitlementDenied):
            ent.issue_classroom_invite(
                teacher_email='prof@ufmg.br',
                classroom_id='turma_01',
                classroom_name='Algoritmos',
                secret=self.SECRET,
                ttl_days=365,
            )

        invite = ent.issue_classroom_invite(
            teacher_email='prof.ada@ufmg.br',
            classroom_id='turma_comp_2026_2',
            classroom_name='Compiladores 2026.2',
            secret=self.SECRET,
            max_seats=2,
            ttl_days=180,
            now=now,
        )

        with tempfile.TemporaryDirectory() as td:
            store = ent.ClassroomSeatStore(Path(td) / 'classroom.sqlite3')
            r1 = store.redeem_invite(invite, 'aluno-1', self.SECRET, now=now + 10)
            self.assertEqual(r1['active_seats'], 1)
            v1 = ent.verify_commercial_license(r1['license_record'], self.SECRET, now=now + 20)
            self.assertEqual(v1['edition'], 'edu_classroom_seat')
            self.assertEqual(v1['classroom_id'], 'turma_comp_2026_2')

            # Idempotent re-redeem by same student does not consume extra seat
            r1_again = store.redeem_invite(invite, 'aluno-1', self.SECRET, now=now + 30)
            self.assertEqual(r1_again['active_seats'], 1)

            r2 = store.redeem_invite(invite, 'aluno-2', self.SECRET, now=now + 40)
            self.assertEqual(r2['active_seats'], 2)

            # 3rd student exceeds max_seats=2 -> denied
            with self.assertRaises(ent.EntitlementDenied):
                store.redeem_invite(invite, 'aluno-3', self.SECRET, now=now + 50)

            # Revoke classroom -> even existing student cannot re-redeem
            store.revoke_classroom('turma_comp_2026_2', now=now + 60)
            with self.assertRaises(ent.EntitlementDenied):
                store.redeem_invite(invite, 'aluno-1', self.SECRET, now=now + 70)

    def test_pricing_json_matches_entitlement_constants(self) -> None:
        pricing_path = Path(__file__).resolve().parent / 'pricing.json'
        data = json.loads(pricing_path.read_text(encoding='utf8'))
        self.assertEqual(data['version'], '1.2.0')
        self.assertEqual(data['free']['monthly_operations'], ent.COMMERCIAL_PLANS['local_free']['monthly_operations'])
        self.assertEqual(data['pro']['monthly_operations'], ent.COMMERCIAL_PLANS['pro']['monthly_operations'])
        self.assertEqual(data['ultra']['monthly_operations'], ent.COMMERCIAL_PLANS['ultra']['monthly_operations'])
        self.assertEqual(data['business']['monthly_operations'], ent.COMMERCIAL_PLANS['business']['monthly_operations'])
        self.assertEqual(data['education']['student']['ultra_upgrade_discount_pct'], ent.ULTRA_EDUCATION_DISCOUNT_PCT)
        self.assertEqual(data['education']['teacher_classroom']['max_seats_per_classroom'], ent.MAX_CLASSROOM_SEATS)


if __name__ == '__main__':
    unittest.main()
