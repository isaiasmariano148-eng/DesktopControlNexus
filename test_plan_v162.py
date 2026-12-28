"""Paid plan in the app against the real license server code (local, throwaway key, simulated Stripe).
Run: NEXUS_LICENSE_SERVER_DIR=<server folder> python -m unittest test_plan_v162"""
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

os.environ['NEXUS_DISABLE_ACTIVATION_PING'] = '1'
import nexus_entitlement as ent
import nexus_license_ed
import desktop_control
import nexus_plan
import nexus_ui

SERVER = os.environ.get('NEXUS_LICENSE_SERVER_DIR', '')
DAY = 86400


def http(url, body=None):
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


class PC:
    """One computer: its own app folder, panel and machine id."""
    def __init__(self, base, name):
        self.name, self.dir = name, base / name
        (self.dir / 'pasta').mkdir(parents=True)
        self.pol = self.dir / 'access.json'
        desktop_control.grant(self.pol, self.dir / 'pasta')
        self.srv, self.url, self.token = nexus_ui.make_ui_server(
            policy_getter=lambda: self.pol, owner_policy_getter=lambda: self.dir / 'none.json', grant_fn=lambda *a: None, revoke_fn=lambda p: None,
            register_fn=lambda c: None, rollback_fn=lambda *a, **k: None, assets_dir=Path(__file__).parent)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def api(self, ep, **body):
        os.environ['NEXUS_TEST_MACHINE_ID'] = self.name
        req = urllib.request.Request(self.url + 'api/' + ep, data=None if ep == 'plan/info' else json.dumps(body).encode(), headers={
            'Content-Type': 'application/json', 'X-Nexus-Session': self.token, 'Origin': '/'.join(self.url.split('/')[:3])})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            return {'http': e.code, **json.loads(e.read())}

    def policy(self, now=None):
        os.environ['NEXUS_TEST_MACHINE_ID'] = self.name
        return ent.resolve_policy(self.pol, license_file=self.dir / 'license.json', now=now)

    def due(self):
        (self.dir / 'license_checked.txt').unlink(missing_ok=True)


@unittest.skipUnless(SERVER, 'NEXUS_LICENSE_SERVER_DIR not set')
class PlanTests(unittest.TestCase):
    def setUp(self):
        self.node = subprocess.Popen(['node', str(Path(SERVER) / 'test' / 'servidor_local.js')], stdout=subprocess.PIPE, text=True)
        info = json.loads(self.node.stdout.readline())
        self.base = f"http://127.0.0.1:{info['port']}"
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        nexus_plan._signed.cache_clear()
        for p in (mock.patch.object(nexus_license_ed, 'LICENSE_PUBLIC_KEY_B64', info['pub']), mock.patch.object(nexus_plan, 'PLAN_API', self.base + '/api/')):
            p.start()
            self.addCleanup(p.stop)
        self.pcs = []

    def tearDown(self):
        for p in self.pcs:
            p.srv.shutdown()
            p.srv.server_close()
        self.node.kill()
        self.node.wait()
        self.node.stdout.close()
        self.tmp.cleanup()
        os.environ.pop('NEXUS_TEST_MACHINE_ID', None)

    def pc(self, name):
        self.pcs.append(PC(Path(self.tmp.name), name))
        return self.pcs[-1]

    def pay(self, edition='pro', days=30, sub='sub_1', inv='in_1', meta=None, product=None, mail='ana@exemplo.com'):
        now = int(time.time())
        http(self.base + '/teste/aviso', {'type': 'checkout.session.completed', 'object': {'id': 'cs_live_abcdefghijklmnop' + sub.replace('_', ''), 'subscription': sub, 'metadata': {'application': 'desktop_control_nexus'}}})
        r = http(self.base + '/teste/aviso', {'type': 'invoice.paid', 'object': {
            'id': inv, 'status': 'paid', 'subscription': sub, 'customer': 'cus_1', 'customer_email': mail, 'customer_address': {'country': 'BR'}, 'currency': 'brl',
            'amount_paid': 1490, 'created': now + days, 'lines': {'data': [{'amount': 1490, 'quantity': 1, 'price': {'product': product or 'dcn_' + edition, 'metadata': meta or {'edition': edition}},
                                                                            'period': {'start': now, 'end': now + days * DAY}}]}}})
        self.assertEqual(r['status'], 200)
        return http(self.base + '/api/licenca?session_id=cs_live_abcdefghijklmnop' + sub.replace('_', '')).get('code')

    def test_every_plan_activates_renews_cancels_and_ends(self):
        for i, ed in enumerate(['essential', 'pro', 'ultra', 'business', 'business_platinum', 'business_black']):
            with self.subTest(ed):
                sub, a = f'sub_{i}', self.pc(ed)
                code = self.pay(ed, sub=sub, inv=f'in_{i}a', mail=f'c{i}@exemplo.com')
                r = a.api('plan/activate', code=code)
                self.assertTrue(r.get('ok') and r['main'], r)
                self.assertEqual(a.policy().edition, ed)
                self.pay(ed, days=60, sub=sub, inv=f'in_{i}b', mail=f'c{i}@exemplo.com')
                a.due()
                info = a.api('plan/info')
                self.assertAlmostEqual(info['expires_at'], time.time() + 65 * DAY, delta=60)
                self.assertTrue(info['authorized'] and info['recurring'], info)
                c = a.api('plan/cancel')
                self.assertTrue(c.get('ok') and c['cancel_at_period_end'], c)
                self.assertAlmostEqual(c['expires_at'], time.time() + 60 * DAY, delta=60)
                self.assertEqual(a.policy().edition, ed)  # still works after canceling
                rec = json.loads((a.dir / 'license.json').read_text('utf8'))
                self.assertFalse(ent.verify_commercial_license(rec, '', now=int(time.time()) + 59 * DAY)['expired'])
                self.assertTrue(ent.verify_commercial_license(rec, '', now=int(time.time()) + 61 * DAY)['expired'])

    def test_failed_cancel_says_so(self):
        a = self.pc('A')
        a.api('plan/activate', code=self.pay())
        http(self.base + '/teste/stripe?ok=0')
        r = a.api('plan/cancel')
        self.assertIn('NÃO foi alterada', json.dumps(r, ensure_ascii=False))
        self.assertFalse(a.api('plan/info')['cancel_at_period_end'])

    def test_second_pc_needs_the_main_pc(self):
        code = self.pay()
        a, b, c = self.pc('A'), self.pc('B'), self.pc('C')
        a.api('plan/activate', code=code)
        r = b.api('plan/activate', code=code)
        self.assertTrue(r.get('need_auth'), r)
        self.assertFalse((b.dir / 'license.json').exists())
        num = a.api('plan/devices', action='authcode')['auth']
        self.assertTrue(b.api('plan/activate', code=code, auth=num[:3] + ' ' + num[3:]).get('ok'))
        self.assertEqual(b.policy().edition, 'pro')
        self.assertNotIn('ok', c.api('plan/activate', code=code, auth=num))  # single use
        self.assertNotIn('auth', b.api('plan/devices', action='authcode'))   # only the main PC sees it
        # Removed by the main PC: back to Free at the next check.
        ids = {d['name']: d for d in a.api('plan/devices', action='list')['devices']}
        self.assertEqual(len(a.api('plan/devices', action='list')['devices']), 2, ids)
        other = next(d['id'] for d in a.api('plan/devices', action='list')['devices'] if not d['main'])
        a.api('plan/devices', action='revoke', revoke_id=other)
        b.due()
        b.api('plan/info')
        self.assertEqual(b.policy().edition, 'local_free')

    def test_copied_license_files_do_nothing_on_another_pc(self):
        a, b = self.pc('A'), self.pc('B')
        a.api('plan/activate', code=self.pay())
        for f in ('license.json', 'license_device.json'):
            (b.dir / f).write_bytes((a.dir / f).read_bytes())
        self.assertEqual(b.policy().edition, 'local_free')
        self.assertEqual(a.policy().edition, 'pro')

    def test_works_offline_for_14_days_only(self):
        a = self.pc('A')
        a.api('plan/activate', code=self.pay())
        with mock.patch.object(nexus_plan, 'PLAN_API', 'http://127.0.0.1:9/'):
            a.due()
            a.api('plan/info')
            self.assertEqual(a.policy().edition, 'pro')
            self.assertIn('NÃO foi alterada', json.dumps(a.api('plan/cancel'), ensure_ascii=False))
        rec = json.loads((a.dir / 'license_device.json').read_text('utf8'))['license']
        self.assertAlmostEqual(rec['expires_at'], time.time() + 14 * DAY, delta=60)
        self.assertFalse(nexus_plan.receipt_ok(a.dir, rec['account_id'], int(time.time()) + 15 * DAY))

    def test_paid_addons_really_turn_on(self):
        a = self.pc('A')
        a.api('plan/activate', code=self.pay())
        base = a.policy()
        self.assertNotIn('remote_form_booster', base.boosters)
        self.pay(sub='sub_b', inv='in_b', meta={'addon': 'booster_turbo_forms'}, product='dcn_addon_booster')
        self.pay(sub='sub_c', inv='in_c', meta={'addon': 'extra_actions'}, product='dcn_addon_actions')
        a.due()
        a.api('plan/info')
        now = a.policy()
        self.assertIn('remote_form_booster', now.boosters)
        self.assertEqual(now.monthly_limit, base.monthly_limit + 100_000)

    def test_cancel_one_addon_and_then_the_plan(self):
        a = self.pc('A')
        a.api('plan/activate', code=self.pay())
        self.pay(sub='sub_b', inv='in_b', meta={'addon': 'booster_turbo_forms'}, product='dcn_addon_booster')
        self.pay(sub='sub_c', inv='in_c', meta={'addon': 'extra_actions'}, product='dcn_addon_actions')
        a.due()
        flags = lambda: {x['id']: x['cancel_at_period_end'] for x in a.api('plan/info')['addons']}
        self.assertEqual(flags(), {'booster_turbo_forms': False, 'extra_actions': False})
        http(self.base + '/teste/stripe?ok=0')
        self.assertNotIn('ok', a.api('plan/cancel', addon='extra_actions'))
        self.assertEqual(flags(), {'booster_turbo_forms': False, 'extra_actions': False})
        http(self.base + '/teste/stripe?ok=1')
        r = a.api('plan/cancel', addon='extra_actions')
        self.assertIn('plano continua igual', r['message'])
        self.assertEqual(flags(), {'booster_turbo_forms': False, 'extra_actions': True})
        self.assertFalse(a.api('plan/info')['cancel_at_period_end'])
        self.assertIn('remote_form_booster', a.policy().boosters)  # both still work: they are paid
        self.assertIn('NÃO', json.dumps(a.api('plan/cancel', addon='extra_pc'), ensure_ascii=False).upper())
        self.assertIsNot(a.api('plan/info')['recurring'], False)  # an unknown add-on does not touch the plan
        a.api('plan/resume', addon='extra_actions')
        self.assertFalse(flags()['extra_actions'])
        r = a.api('plan/cancel')
        self.assertIn('complementos também foram cancelados', r['message'])
        self.assertEqual(flags(), {'booster_turbo_forms': True, 'extra_actions': True})

    def test_addon_never_opens_the_pro_checkout(self):
        a = self.pc('A')
        self.assertIn('Primeiro contrate', json.dumps(a.api('plan/checkout-addons', addons={}), ensure_ascii=False))
        a.api('plan/activate', code=self.pay())
        with mock.patch.object(nexus_ui, '_geo_market_server', lambda: 'US'):
            self.assertIn('Nada foi cobrado', json.dumps(a.api('plan/checkout-addons', addons={'extra_pc': 1}), ensure_ascii=False))

    def test_addons_on_sale_and_never_sold_twice(self):
        a = self.pc('A')
        a.api('plan/activate', code=self.pay())
        with mock.patch.object(nexus_ui, '_geo_market_server', lambda: 'BR'):
            r = a.api('plan/checkout-addons', addons={'booster_turbo_forms': 1, 'extra_actions': 1, 'extra_pc': 1})
            self.assertEqual([x['id'] for x in r['links']], ['booster_turbo_forms', 'extra_actions', 'extra_pc'])
            self.assertEqual(len({x['url'].split('?')[0] for x in r['links']}), 3)
            self.assertTrue(all(x['url'].startswith('https://buy.stripe.com/') and x['url'].endswith('?locked_prefilled_email=ana%40exemplo.com') for x in r['links']))
            self.pay(sub='sub_b', inv='in_b', meta={'addon': 'booster_turbo_forms'}, product='dcn_addon_booster')
            r = a.api('plan/checkout-addons', addons={'booster_turbo_forms': 1})  # paid a moment ago
            self.assertNotIn('links', r)
            self.assertIn('já tem este complemento', json.dumps(r, ensure_ascii=False))
            self.assertIn('links', a.api('plan/checkout-addons', addons={'extra_pc': 1}))

    def test_changing_plans_never_charges_two(self):
        a = self.pc('A')
        a.api('plan/activate', code=self.pay())
        self.pay(sub='sub_p', inv='in_p', meta={'addon': 'extra_pc'}, product='dcn_addon_pc')
        with mock.patch.object(nexus_ui, '_geo_market_server', lambda: 'BR'):
            buy = lambda ed, pm='card': a.api('plan/checkout', edition=ed, cycle='month', payment_method=pm)
            self.assertIn('já tem o plano PRO', buy('pro')['error'])
            self.assertIn('escolha cartão', buy('ultra', 'pix')['error'])
            r = buy('ultra')
            self.assertIn('o antigo para de renovar', r['note'])
            self.assertTrue(r['checkout_url'].endswith('?locked_prefilled_email=ana%40exemplo.com'))
            old = nexus_plan._read(a.dir / 'license.json')
            http(self.base + '/teste/stripe?ok=0')
            new = self.pay('ultra', sub='sub_2', inv='in_2')
            r = a.api('plan/activate', code=new)
            self.assertTrue(r['ok'] and 'tenta de novo sozinho' in r['note'], r)
            http(self.base + '/teste/stripe?ok=1')
            a.due()
            a.api('plan/info')  # the pending stop is done here
            self.assertFalse((a.dir / 'license_previous.json').exists())
            st = nexus_plan.call('assinatura', {'license': nexus_plan.pack(old), 'action': 'status'})[1]
            self.assertTrue(st['cancel_at_period_end'])
            info = a.api('plan/info')
            self.assertEqual((info['edition'], info['cancel_at_period_end'], [(x['id'], x['cancel_at_period_end']) for x in info['addons']]), ('ultra', False, [('extra_pc', False)]))
            self.assertEqual(a.policy().edition, 'ultra')
            a.api('plan/cancel')
            self.assertEqual(buy('ultra').get('note'), '')  # canceled: free to buy again

    def test_plan_of_another_account_is_not_stopped(self):
        a = self.pc('A')
        a.api('plan/activate', code=self.pay())
        old = nexus_plan._read(a.dir / 'license.json')
        r = a.api('plan/activate', code=self.pay('ultra', sub='sub_2', inv='in_2', mail='bia@exemplo.com'))
        self.assertIn('outro e-mail', r['note'])
        self.assertFalse(nexus_plan.call('assinatura', {'license': nexus_plan.pack(old), 'action': 'status'})[1]['cancel_at_period_end'])

    def test_license_file_read_and_written_at_the_same_time(self):
        f, bad = Path(self.tmp.name) / 'license.json', []
        nexus_plan._write(f, {'license': {'n': -1}})

        def write():
            for i in range(300):
                try:
                    nexus_plan._write(f, {'license': {'n': i}})
                except OSError as e:
                    bad.append(repr(e))

        def read():
            for _ in range(600):
                if not nexus_plan._read(f):
                    bad.append('empty')
        ts = [threading.Thread(target=t) for t in (write, write, read)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        self.assertEqual(bad, [])

    def test_paid_addon_arrives_while_my_plan_is_open(self):
        a = self.pc('A')
        a.api('plan/activate', code=self.pay())
        a.api('plan/info')
        self.pay(sub='sub_p', inv='in_p', meta={'addon': 'extra_pc'}, product='dcn_addon_pc')
        self.assertEqual(a.api('plan/info')['addons'], [])  # less than a minute since the last check
        stamp = a.dir / 'license_checked.txt'
        os.utime(stamp, (time.time() - 61,) * 2)
        self.assertEqual([x['id'] for x in a.api('plan/info')['addons']], ['extra_pc'])
        self.assertEqual(a.api('plan/devices', action='list')['limit'], 5)  # Pro has 4

    def test_ultra_is_not_charged_for_the_included_booster(self):
        a = self.pc('A')
        a.api('plan/activate', code=self.pay(meta={'edition': 'ultra'}))
        with mock.patch.object(nexus_ui, '_geo_market_server', lambda: 'BR'):
            self.assertIn('incluso no plano Ultra', json.dumps(a.api('plan/checkout-addons', addons={'booster_turbo_forms': 1}), ensure_ascii=False))

    def test_remote_rule_one_paid_side_is_enough(self):
        a, b = self.pc('A'), self.pc('B')
        a.api('plan/activate', code=self.pay())
        self.assertTrue(a.api('remote-session/guest-start')['covered'])
        free = b.api('remote-session/guest-start')
        self.assertTrue(free.get('ok'), free)  # the free side may join; the other side decides
        self.assertFalse(free['covered'])


if __name__ == '__main__':
    unittest.main()
