"""Regression checks for the firmware-image inspector, on synthetic images only.

Run from the repository root (stdlib only, well under a second):

    python3 -I -m unittest discover -s research/firmware-catalog/tests -v
"""

import hashlib
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import inspect_images as ii  # noqa: E402


def app_image(payload_len: int) -> bytes:
    """A minimal ESP32-S3 app image: one segment, appended SHA-256, padded like esptool."""
    header = bytearray(24)
    header[0] = 0xE9
    header[1] = 1  # segment count
    header[3] = 0x30  # 8 MB flash
    struct.pack_into('<H', header, 12, 9)  # chip id: esp32s3
    header[23] = 1  # hash appended
    body = bytes(header) + struct.pack('<II', 0x3C000000, payload_len) + b'\x11' * payload_len
    pad = (15 - len(body) % 16) % 16
    body += b'\0' * pad + b'\xef'  # checksum byte ends a 16-byte block
    return body + hashlib.sha256(body).digest()


def table_entry(label: str, ptype: int, subtype: int, offset: int, size: int) -> bytes:
    return b'\xaa\x50' + bytes([ptype, subtype]) + struct.pack('<II', offset, size) + label.encode().ljust(16, b'\0') + b'\0' * 4


def merged_image(entries: list, app: bytes, extra: dict | None = None) -> bytes:
    image = bytearray(b'\xff' * (0x10000 + len(app)))
    image[0:4] = b'\xe9\x03\x02\x30'  # stand-in bootloader header
    table = b''.join(table_entry(*e) for e in entries)
    table += b'\xeb\xeb' + b'\xff' * 14 + hashlib.md5(table).digest()
    image[0x8000 : 0x8000 + len(table)] = table
    image[0x10000 : 0x10000 + len(app)] = app
    for offset, payload in (extra or {}).items():
        if len(image) < offset + len(payload):
            image.extend(b'\xff' * (offset + len(payload) - len(image)))
        image[offset : offset + len(payload)] = payload
    return bytes(image)


def inspect_bytes(data: bytes) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'image.bin'
        path.write_bytes(data)
        return ii.inspect(path)


BIT_PIRATE_LIKE = [
    ('nvs', 1, 0x02, 0x9000, 0x6000),
    ('phy_init', 1, 0x01, 0xF000, 0x1000),
    ('factory', 0, 0x00, 0x10000, 0x400000),
    ('spiffs', 1, 0x82, 0x410000, 0x3E0000),
    ('coredump', 1, 0x03, 0x7F0000, 0x10000),
]


class LauncherPlanTests(unittest.TestCase):
    def test_empty_spiffs_gets_default_size_above_the_resident(self):
        result = inspect_bytes(merged_image(BIT_PIRATE_LIKE, app_image(0x3DF000)))
        launcher = result['launcher']
        self.assertEqual(result['kind'], 'merged')
        self.assertEqual(launcher['app_slot'], '0x3e0000')
        self.assertEqual(launcher['data'], [{'label': 'spiffs', 'subtype': 'spiffs', 'size': '0x70000', 'payload_copied': False}])
        first = launcher['first_guest']
        self.assertEqual(first['outcome'], 'fits')
        self.assertTrue(first['resident_still_first_spiffs'])
        created = {c['label']: c['offset'] for c in first['created']}
        self.assertEqual(created, {'guest': '0x350000', 'spiffs': '0x730000'})

    def test_later_guest_reuses_the_surviving_spiffs(self):
        later = inspect_bytes(merged_image(BIT_PIRATE_LIKE, app_image(0x3DF000)))['launcher']['later_guest']
        self.assertEqual(later['outcome'], 'fits')
        self.assertEqual([c['label'] for c in later['created']], ['guest'])

    def test_too_large_for_the_resident_layout_needs_the_layout_menu(self):
        bruce_like = [
            ('nvs', 1, 0x02, 0x9000, 0x6000),
            ('factory', 0, 0x00, 0x10000, 0x4E0000),
            ('spiffs', 1, 0x82, 0x4F0000, 0x300000),
        ]
        launcher = inspect_bytes(merged_image(bruce_like, app_image(0x44A000)))['launcher']
        self.assertEqual(launcher['app_slot'], '0x450000')
        self.assertEqual(launcher['first_guest']['outcome'], 'layout-menu')
        self.assertEqual(launcher['first_guest']['needed'], '0x4c0000')

    def test_app_only_image_creates_no_data_partitions(self):
        result = inspect_bytes(app_image(0x1AF000))
        self.assertEqual(result['kind'], 'app-only')
        self.assertEqual(result['launcher']['data'], [])
        self.assertEqual(result['launcher']['first_guest']['outcome'], 'fits')

    def test_littlefs_subtype_named_spiffs_is_incompatible_with_the_surviving_spiffs(self):
        entries = [e if e[0] != 'spiffs' else ('spiffs', 1, 0x83, e[3], e[4]) for e in BIT_PIRATE_LIKE]
        launcher = inspect_bytes(merged_image(entries, app_image(0x100000)))['launcher']
        self.assertEqual(launcher['first_guest']['outcome'], 'fits')
        self.assertEqual(launcher['later_guest']['outcome'], 'layout-menu')

    def test_fat_vfs_gets_the_default_fat_size(self):
        entries = [
            ('nvs', 1, 0x02, 0x9000, 0x6000),
            ('factory', 0, 0x00, 0x10000, 0x2F0000),
            ('vfs', 1, 0x81, 0x300000, 0x500000),
        ]
        launcher = inspect_bytes(merged_image(entries, app_image(0x240000)))['launcher']
        self.assertEqual(launcher['data'][0]['size'], '0x70000')
        created = {c['label']: c['subtype'] for c in launcher['first_guest']['created']}
        self.assertEqual(created, {'guest': 'ota_1', 'vfs': 'fat'})

    def test_named_spiffs_payload_keeps_its_declared_size_and_is_copied(self):
        entries = [
            ('nvs', 1, 0x02, 0x9000, 0x5000),
            ('app0', 0, 0x10, 0x10000, 0x200000),
            ('assets', 1, 0x82, 0x210000, 0x100000),
        ]
        image = merged_image(entries, app_image(0x80000), extra={0x210000: b'\x01' * 64})
        data = inspect_bytes(image)['launcher']['data']
        self.assertEqual(data, [{'label': 'assets', 'subtype': 'spiffs', 'size': '0x100000', 'payload_copied': True}])

    def test_use_remaining_spiffs_takes_the_largest_free_range_above_the_resident(self):
        entries = [
            ('nvs', 1, 0x02, 0x9000, 0x5000),
            ('app0', 0, 0x10, 0x10000, 0x280000),
            ('spiffs', 1, 0x82, 0x290000, 0x560000),
        ]
        launcher = inspect_bytes(merged_image(entries, app_image(0xF0000)))['launcher']
        self.assertEqual(launcher['data'][0]['size'], 'use-remaining')
        first = launcher['first_guest']
        self.assertEqual(first['outcome'], 'fits')
        self.assertTrue(first['resident_still_first_spiffs'])
        self.assertEqual({c['label']: (c['offset'], c['size']) for c in first['created']}, {'guest': ('0x350000', '0x100000'), 'spiffs': ('0x450000', '0x3b0000')})
        later = launcher['later_guest']
        self.assertEqual(later['outcome'], 'fits')
        self.assertTrue(later['resident_still_first_spiffs'])
        # The surviving spiffs is dropped from the table (not erased) and recreated in the largest range.
        self.assertEqual({c['label']: c['offset'] for c in later['created']}, {'guest': '0x3c0000', 'spiffs': '0x4c0000'})

    def test_second_app_in_a_dual_image_is_not_installed(self):
        entries = [
            ('nvs', 1, 0x02, 0x9000, 0x5000),
            ('app0', 0, 0x10, 0x10000, 0x200000),
            ('app1', 0, 0x11, 0x210000, 0x200000),
            ('spiffs', 1, 0x82, 0x410000, 0x3E0000),
        ]
        launcher = inspect_bytes(merged_image(entries, app_image(0xF0000)))['launcher']
        self.assertEqual(launcher['apps_not_installed'], ['app1'])
        self.assertEqual(launcher['app_offset_in_image'], '0x10000')

    def test_empty_label_becomes_spiffs(self):
        entries = [('nvs', 1, 0x02, 0x9000, 0x5000), ('app0', 0, 0x10, 0x10000, 0x200000), ('', 1, 0x82, 0x210000, 0x100000)]
        data = inspect_bytes(merged_image(entries, app_image(0x80000)))['launcher']['data']
        self.assertEqual(data[0]['label'], 'spiffs')


class RegressionAgainstTheDevice(unittest.TestCase):
    def test_bit_pirate_first_guest_layout_matches_rehearsal_expectation(self):
        # docs/guides/m5launcher-migration.md, attempt 2 step F: guest spiffs at 0x730000, size 0x70000.
        layout = ii.try_install(ii.RESIDENT_LAYOUT, 0x3E0000, [{'label': 'spiffs', 'subtype': 0x82, 'size': 0x70000, 'payload': False}], True)
        self.assertIsNotNone(layout)
        spiffs = [e for e in layout[0] if e[0] == 'spiffs']
        self.assertEqual(spiffs, [('spiffs', 1, 0x82, 0x730000, 0x70000)])


if __name__ == '__main__':
    unittest.main()
