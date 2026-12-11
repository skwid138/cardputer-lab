"""Regression checks for the post-Stage-8 placement replay, on synthetic images only.

Run from the repository root (stdlib only, about a second):

    python3 -I -B -m unittest discover -s research/guest-environments/tests -v

The replay (`lifecycle/replay_post_stage8.py`) reuses the firmware-catalog inspector and
cardlab's compaction rule; nothing here duplicates them. No firmware binary is in Git: the
tests build merged images whose Launcher-relevant properties (app slot after measurement,
data plan) equal those of the public Meshtastic 2.7.26 ADV and Bit Pirate v1.8 images, and
check that the replay's steps equal the ones recorded from those public images
(`lifecycle/results/replay-post-stage8-public.json`). Every result is [model] at Launcher
3.0.0 rules: modelled, not observed on a device.
"""

import hashlib
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'lifecycle'))

import replay_post_stage8 as rp  # noqa: E402


def app_image(payload_len: int) -> bytes:
    """A minimal ESP32-S3 app image: one segment, appended SHA-256, padded like esptool."""
    header = bytearray(24)
    header[0] = 0xE9
    header[1] = 1
    header[3] = 0x30
    struct.pack_into('<H', header, 12, 9)
    header[23] = 1
    body = bytes(header) + struct.pack('<II', 0x3C000000, payload_len) + b'\x11' * payload_len
    pad = (15 - len(body) % 16) % 16
    body += b'\0' * pad + b'\xef'
    return body + hashlib.sha256(body).digest()


def table_entry(label, ptype, subtype, offset, size):
    return b'\xaa\x50' + bytes([ptype, subtype]) + struct.pack('<II', offset, size) + label.encode().ljust(16, b'\0') + b'\0' * 4


def merged_image(entries, app):
    image = bytearray(b'\xff' * (0x10000 + len(app)))
    image[0:4] = b'\xe9\x03\x02\x30'
    table = b''.join(table_entry(*e) for e in entries)
    table += b'\xeb\xeb' + b'\xff' * 14 + hashlib.md5(table).digest()
    image[0x8000:0x8000 + len(table)] = table
    image[0x10000:0x10000 + len(app)] = app
    return bytes(image)


# Same table shape as the public Meshtastic ADV factory image (two 0x330000 app slots, a
# 0x180000 spiffs without payload); an app that measures just under 0x220000.
MESHTASTIC_LIKE = merged_image([
    ('nvs', 1, 0x02, 0x9000, 0x5000),
    ('otadata', 1, 0x00, 0xE000, 0x2000),
    ('app0', 0, 0x10, 0x10000, 0x330000),
    ('app1', 0, 0x11, 0x340000, 0x330000),
    ('spiffs', 1, 0x82, 0x670000, 0x180000),
], app_image(0x21E000))
# Same shape as Bit Pirate v1.8: a 0x400000 factory app and a 0x3E0000 spiffs without payload.
BIT_PIRATE_LIKE = merged_image([
    ('nvs', 1, 0x02, 0x9000, 0x6000),
    ('phy_init', 1, 0x01, 0xF000, 0x1000),
    ('factory', 0, 0x00, 0x10000, 0x400000),
    ('spiffs', 1, 0x82, 0x410000, 0x3E0000),
    ('coredump', 1, 0x03, 0x7F0000, 0x10000),
], app_image(0x3DF000))


def run_replay(**kw):
    with tempfile.TemporaryDirectory() as tmp:
        mt, bp = Path(tmp) / 'mt.bin', Path(tmp) / 'bp.bin'
        mt.write_bytes(MESHTASTIC_LIKE)
        bp.write_bytes(BIT_PIRATE_LIKE)
        return rp.replay(REPO, mt, bp, **kw)


def step(out, arch, prefix):
    found = [s for s in out['steps'] if s['arch'] == arch and s['step'].startswith(prefix)]
    assert len(found) == 1, (arch, prefix, [s['step'] for s in out['steps']])
    return found[0]


class ReplayMatchesThePublicRecord(unittest.TestCase):
    """The synthetic inputs reproduce every step recorded from the public images."""

    @classmethod
    def setUpClass(cls):
        cls.out = run_replay()
        cls.recorded = json.loads((ROOT / 'lifecycle/results/replay-post-stage8-public.json').read_text())

    def test_inputs_have_the_public_slots_and_data_plans(self):
        for name in ('meshtastic', 'bit_pirate'):
            got, want = self.out['inputs'][name], self.recorded['inputs'][name]
            self.assertEqual((got['app_slot'], got['data']), (want['app_slot'], want['data']))

    def test_every_step_equals_the_recorded_public_replay(self):
        self.assertEqual(self.out['steps'], self.recorded['steps'])


class ReplayFindings(unittest.TestCase):
    """The decision-relevant placement facts, each [model] at 3.0.0 rules."""

    @classmethod
    def setUpClass(cls):
        cls.out = run_replay()

    def test_meshtastic_does_not_fit_beside_bit_pirate(self):
        s = step(self.out, 'C/S2', '1 ')
        self.assertEqual((s['outcome'], s['free']), ('layout-menu', '0x60000'))

    def test_deleting_bit_pirate_moves_the_guest_spiffs_without_self_overlap(self):
        s = step(self.out, 'C/S2', '2 ')
        self.assertEqual(s['moves'], [{'label': 'spiffs', 'from': '0x730000', 'to': '0x350000', 'size': '0x70000',
                                       'overlaps_source': False}])

    def test_meshtastic_inherits_the_surviving_spiffs(self):
        s = step(self.out, 'C/S2', '3 ')
        self.assertEqual(s['reused_data_labels'], ['spiffs'])
        self.assertEqual([(c['label'], c['offset'], c['size']) for c in s['created']], [('mshtst', '0x3c0000', '0x220000')])

    def test_rdata_first_delete_moves_mcdata_and_bit_pirate_over_its_own_source(self):
        s = step(self.out, 'R-data', "a' ")
        moves = {m['label']: m for m in s['moves']}
        self.assertEqual((moves['mcdata']['from'], moves['mcdata']['to']), ('0x2e0000', '0x170000'))
        self.assertTrue(moves['bitpir']['overlaps_source'])
        # Bit Pirate's destination also covers mcdata's old offset: after mcdata moves, the
        # table in force (written last) still points there (see test_lifecycle_flows).
        bp_from, bp_to, bp_size = (int(moves['bitpir'][k], 16) for k in ('from', 'to', 'size'))
        self.assertTrue(bp_to <= 0x2E0000 < bp_to + bp_size)

    def test_capacities(self):
        self.assertEqual(step(self.out, 'R-data', 'b ')['largest_app_with_existing_spiffs'], '0x5b0000')
        self.assertEqual(step(self.out, 'D', 'free')['free'], '0x620000')


class OtaRenumbering(unittest.TestCase):
    """Launcher renumbers OTA subtypes after a delete (normalizeOtaSubtypes, app_registry.cpp:138-144,
    482 @ 4b06de6). The original replay keeps the old subtypes; the option applies the rule."""

    def test_default_output_is_unchanged(self):
        s = step(run_replay(), 'R-data', "a' ")
        self.assertEqual({e['label']: e['subtype'] for e in s['layout'] if e['type'] == 'app'}['bitpir'], '0x11')

    def test_with_renumbering_the_remaining_guest_becomes_ota_0(self):
        s = step(run_replay(normalize_ota=True), 'R-data', "a' ")
        apps = {e['label']: e['subtype'] for e in s['layout'] if e['type'] == 'app'}
        self.assertEqual(apps, {'app0': '0x20', 'bitpir': '0x10'})


if __name__ == '__main__':
    unittest.main()
