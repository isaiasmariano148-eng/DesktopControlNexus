"""The English text must match what the panel really writes, and the card titles must stay on their own cards."""
import json
import re
import unittest

import nexus_ui
from nexus_ui_en import TXT_EN


class PanelEnglish(unittest.TestCase):
    def test_text_goes_into_the_page_as_valid_json(self):
        self.assertIn('const TXT_EN=__TXT_EN__;', nexus_ui.HTML_TEMPLATE)
        self.assertEqual(json.loads(json.dumps(TXT_EN, ensure_ascii=False)), TXT_EN)
        self.assertFalse([k for k in TXT_EN if k != re.sub(r'\s+', ' ', k).strip()], 'keys are compared with collapsed spaces')

    def test_no_portuguese_left_in_the_english_text(self):
        # NX-TURMA is the real prefix of the class codes
        left = [v for v in TXT_EN.values() if re.search(r'[ãõç]|\b(você|não|para|sua|pasta|turma)\b', v.replace('NX-TURMA', '').replace('Isaías', ''), re.I)]
        self.assertEqual(left, [])

    def test_class_card_is_skipped_when_titles_are_translated(self):
        line = next(l for l in nexus_ui.HTML_TEMPLATE.splitlines() if 't.ovH3[i]' in l)
        self.assertIn("!ch.closest('#studentClassroomModeCard')", line)


if __name__ == '__main__':
    unittest.main()
