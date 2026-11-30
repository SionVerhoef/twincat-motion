"""Tests for scripts/nc_error.py. Standard library only."""
import contextlib
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, '..', 'scripts', 'nc_error.py')
TEMPLATES = pathlib.Path(HERE, '..', 'templates')
sys.path.insert(0, os.path.join(HERE, '..', 'scripts'))

import nc_error  # noqa: E402


class Parse(unittest.TestCase):
    def test_every_notation_of_one_code(self):
        for text in ('0x4550', '0X4550', '16#4550', '16#45_50', '4550', '17744', ' 0x4550 '):
            self.assertEqual(nc_error.parse(text)[0], 0x4550, text)

    def test_letters_mean_hex(self):
        self.assertEqual(nc_error.parse('4b09'), (0x4B09, 'hex'))

    def test_bare_digits_never_ambiguous_in_nc_range(self):
        # Four digits can only be an NC code as hex, five only as decimal.
        for code in list(nc_error.CODES) + [0x4000, 0x4FFF, 0x8100, 0x81FF]:
            self.assertEqual(nc_error.parse('%X' % code)[0], code)
            self.assertEqual(nc_error.parse(str(code)), (code, 'decimal'))

    def test_garbage_rejected(self):
        for text in ('', 'axis', '0xZZ', '45.50', '10#7a'):
            with self.assertRaises(ValueError):
                nc_error.parse(text)

    def test_ads_codes_hex_or_decimal(self):
        # Outside the NC range, whichever reading is an ADS code wins.
        for text in ('0x0745', '0x745', '16#0745', '0745', '745', '1861', '10#1861'):
            self.assertEqual(nc_error.parse(text)[0], 0x0745, text)
        self.assertEqual(nc_error.parse('1798'), (0x0706, 'decimal'))
        self.assertEqual(nc_error.parse('0706'), (0x0706, 'hex'))
        self.assertEqual(nc_error.parse('6'), (6, 'decimal'))

    def test_nc_reading_still_wins(self):
        # 4096 is RTime 0x1000 as decimal, but four bare digits stay an NC code.
        self.assertEqual(nc_error.parse('4096'), (0x4096, 'hex'))
        self.assertEqual(nc_error.parse('10#4096'), (0x1000, 'decimal'))

    def test_two_digit_ads_code_is_ambiguous(self):
        with self.assertRaises(ValueError) as cm:
            nc_error.parse('18')
        self.assertIn('10#18', str(cm.exception))
        self.assertEqual(nc_error.parse('10#18'), (0x12, 'decimal'))
        self.assertEqual(nc_error.parse('0x18'), (0x18, 'hex'))


class Lookup(unittest.TestCase):
    def test_curated_code_full_answer(self):
        r = nc_error.lookup('0x4550')
        self.assertTrue(r['known'])
        self.assertEqual(r['family'], 'Controller')
        self.assertIn('lag', r['label'].lower())
        self.assertTrue(r['check'])
        self.assertTrue(r['link'].endswith('513140491.html'))

    def test_feed_enable_directions_not_swapped(self):
        minus, plus = nc_error.lookup('4357'), nc_error.lookup('4358')
        self.assertIn('minus', minus['label'])
        self.assertIn('Enable_Negative', minus['meaning'])
        self.assertIn('plus', plus['label'])
        self.assertIn('Enable_Positive', plus['meaning'])

    def test_enable_missing_vs_drive_not_ready(self):
        self.assertIn('enable', nc_error.lookup('0x4223')['label'].lower())
        drive = nc_error.lookup('0x4225')
        self.assertIn('drive', drive['label'].lower())
        self.assertEqual(drive['handoff'], 'cia402-motion')

    def test_unknown_code_gets_family_never_a_neighbour(self):
        r = nc_error.lookup('0x435A')     # between two curated codes
        self.assertFalse(r['known'])
        self.assertEqual(r['family'], 'Axis')
        self.assertNotIn('label', r)
        self.assertIn('nearby code', r['note'])
        self.assertEqual(r['kind'], 'raised while commanding or moving the axis')

    def test_sub_range_kind(self):
        self.assertIn('parameter', nc_error.lookup('0x4306')['kind'])
        self.assertIn('start-up', nc_error.lookup('0x4342')['kind'])

    def test_nc_plc_library_ranges(self):
        nci = nc_error.lookup('19217')    # 0x4B11
        self.assertFalse(nci['known'])
        self.assertIn('NCI', nci['kind'])
        self.assertNotIn('Tc2_MC2', nci['family'])
        self.assertIn('Tc2_MC2', nc_error.lookup('0x4B08')['kind'])
        self.assertIn('buffered', nc_error.lookup('0x4B62')['kind'])

    def test_mc3_gets_pointer(self):
        r = nc_error.lookup('0x8145')
        self.assertIn('MC3', r['family'])
        self.assertIn('Tc2_MC2 only', r['action'])

    def test_kinematics_out_of_scope(self):
        self.assertIn('outside this skill', nc_error.lookup('0x4C00')['action'])

    def test_not_an_nc_code(self):
        r = nc_error.lookup('0x3000')
        self.assertNotIn('family', r)
        self.assertIn('ADS', r['note'])

    def test_ads_code_explained(self):
        r = nc_error.lookup('1798')          # decimal, as a PLC watch shows it
        self.assertTrue(r['known'])
        self.assertEqual(r['code'], '0x0706')
        self.assertEqual(r['symbol'], 'ADSERR_DEVICE_INVALIDDATA')
        self.assertIn('ADS', r['family'])
        self.assertIn('refused', r['kind'])
        self.assertEqual(r['link'], nc_error.ADS_PAGE)
        self.assertIn('MC_Reset', r['action'])

    def test_ads_timeout_is_client_side(self):
        r = nc_error.lookup('0x0745')
        self.assertIn('Timeout', r['label'])
        self.assertIn('calling side', r['kind'])
        self.assertIn('read back', ' '.join(r['check']))

    def test_ads_port_and_size(self):
        self.assertIn('500', ' '.join(nc_error.lookup('6')['check']))
        self.assertIn('axis ID', nc_error.lookup('0x0702')['meaning'])
        self.assertIn('SIZEOF', ' '.join(nc_error.lookup('0x0705')['check']))

    def test_ads_hresult_form(self):
        r = nc_error.lookup('0x98110745')
        self.assertEqual((r['code'], r['hresult']), ('0x0745', '0x98110745'))
        self.assertEqual(nc_error.lookup('2551252805')['code'], '0x0745')
        self.assertNotIn('family', nc_error.lookup('0x98110F45'))   # no such ADS code

    def test_unknown_ads_code_gets_family_never_a_neighbour(self):
        for text in ('0x0746', '0x0711', '0x0050', '0x0505', '0x1001'):
            r = nc_error.lookup(text)
            self.assertFalse(r['known'], text)
            self.assertNotIn('label', r, text)
            self.assertIn('nearby code', r['note'], text)
            self.assertEqual(r['link'], nc_error.ADS_PAGE, text)
        self.assertIn('calling side', nc_error.lookup('0x0746')['kind'])
        self.assertIn('refused', nc_error.lookup('0x0711')['kind'])
        self.assertIn('RTime', nc_error.lookup('0x1001')['family'])

    def test_template_codes(self):
        # The templates point users at this tool; their own codes must not read as ADS.
        r = nc_error.lookup('16#0001_0103')
        self.assertEqual(r['label'], 'FB_HomePlc.cErrSearchTime')
        self.assertIn('template', r['family'])
        self.assertEqual(nc_error.lookup('65794')['label'], 'FB_HomePlc.cErrMoveOffTime')
        self.assertIn('not one of them', nc_error.lookup('0x00010999')['note'])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(nc_error.main(['16#0001_0202']), 0)

    def test_template_codes_match_templates(self):
        # Every cErr constant in templates/ is in TEMPLATE_CODES, and nothing else is.
        found = {}
        for path in sorted(TEMPLATES.glob('*.TcPOU')):
            for name, value in re.findall(r'(cErr\w+)\s*:\s*UDINT\s*:=\s*16#([0-9A-Fa-f_]+)',
                                          path.read_text(encoding='utf-8-sig')):
                found[int(value.replace('_', ''), 16)] = (path.stem, name)
        self.assertEqual(found, {k: v[:2] for k, v in nc_error.TEMPLATE_CODES.items()})

    def test_superposition_partial_vs_refused(self):
        # One apart, different situations: one ran short, one never started.
        partial, refused = nc_error.lookup('0x4243'), nc_error.lookup('0x4245')
        self.assertIn('partly', partial['label'])
        self.assertIn('warning', partial['meaning'])
        self.assertIn('refused', refused['label'])
        self.assertEqual(nc_error.lookup('16963')['code'], '0x4243')   # decimal WarningId

    def test_coupling_codes_known(self):
        self.assertIn('blending', nc_error.lookup('0x4296')['meaning'].lower())
        self.assertIn('standstill', nc_error.lookup('0x425A')['meaning'])
        self.assertIn('zero', nc_error.lookup('0x421B')['label'].lower())
        for code in ('0x4216', '0x4261'):
            self.assertIn('table', nc_error.lookup(code)['label'].lower(), code)
        self.assertEqual(nc_error.lookup('0x4A06')['family'],
                         'Table (cam and characteristic tables)')

    def test_field_test_codes(self):
        # Codes seen in the 4024.55 field test, each tied to the call that raised it.
        self.assertIn('MC_Halt', ' '.join(nc_error.lookup('0x4267')['check']))
        self.assertIn('0x4267', ' '.join(nc_error.lookup('0x4B08')['check']))
        self.assertIn('GearInDyn', ' '.join(nc_error.lookup('0x4251')['check']))
        self.assertIn('zero', nc_error.lookup('17241')['meaning'])     # decimal of 0x4359
        self.assertIn('master', nc_error.lookup('0x425A')['meaning'])
        self.assertIn('MC_Halt', ' '.join(nc_error.lookup('0x4B0A')['check']))

    def test_bus_codes_hand_off(self):
        for code in ('0x4466', '0x4651', '0x4655'):
            self.assertEqual(nc_error.lookup(code)['handoff'], 'ethercat-diagnostics', code)


class Table(unittest.TestCase):
    def test_curated_subset_stays_small(self):
        # Legal rule: a selection of the codes that come up, never the full vendor list.
        self.assertLessEqual(len(nc_error.CODES), 100)
        self.assertLessEqual(len(nc_error.ADS_CODES), 20)

    def test_ads_entries_complete_and_apart_from_nc(self):
        for code, e in nc_error.ADS_CODES.items():
            self.assertIsNotNone(nc_error.ads_family(code), hex(code))
            self.assertFalse(nc_error.in_nc_range(code), hex(code))
            self.assertTrue(e['symbol'] and e['label'] and e['meaning'], hex(code))
            self.assertIsInstance(e['check'], list, hex(code))
            self.assertTrue(e['check'], hex(code))
        for lo, hi, _ in nc_error.ADS_FAMILIES:
            self.assertLess(hi, 0x4000)

    def test_every_code_in_a_family_with_a_page(self):
        for code in nc_error.CODES:
            _, fam = nc_error.family_of(code)
            self.assertIsNotNone(fam, hex(code))
            self.assertTrue(fam['page'], hex(code))

    def test_entries_complete(self):
        skills = {'cia402-motion', 'ethercat-diagnostics', 'twincat-scope', 'twincat-st'}
        for code, e in nc_error.CODES.items():
            self.assertTrue(e['label'] and e['meaning'] and e['check'], hex(code))
            self.assertIsInstance(e['check'], list, hex(code))
            if 'handoff' in e:
                self.assertIn(e['handoff'], skills, hex(code))

    def test_all_text_is_ascii(self):
        # A legacy Windows console must print every answer unchanged.
        for code in (list(nc_error.CODES) + list(nc_error.ADS_CODES)
                     + [0x4359, 0x8145, 0x4C00, 0x0746, 0x3000]):
            nc_error.render(nc_error.lookup(hex(code))).encode('ascii')


class Cli(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, SCRIPT] + list(args),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True)

    def test_text_and_exit_zero(self):
        p = self.run_cli('0x4357')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('Feed enable minus missing', p.stdout)

    def test_json_one_and_many(self):
        one = json.loads(self.run_cli('0x4550', '--json').stdout)
        self.assertEqual(one['code'], '0x4550')
        many = json.loads(self.run_cli('4357', '4358', '--json').stdout)
        self.assertEqual([r['code'] for r in many], ['0x4357', '0x4358'])

    def test_non_nc_code_exits_one(self):
        self.assertEqual(self.run_cli('0x3000').returncode, 1)

    def test_ads_code_exits_zero(self):
        p = self.run_cli('1861')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('ADSERR_CLIENT_SYNCTIMEOUT', p.stdout)

    def test_ambiguous_exits_two(self):
        self.assertEqual(self.run_cli('18').returncode, 2)

    def test_bad_input_exits_two(self):
        self.assertEqual(self.run_cli('axis').returncode, 2)

    def test_list(self):
        p = self.run_cli('--list', '--json')
        self.assertEqual(len(json.loads(p.stdout)), len(nc_error.CODES) + len(nc_error.ADS_CODES))


if __name__ == '__main__':
    unittest.main()
