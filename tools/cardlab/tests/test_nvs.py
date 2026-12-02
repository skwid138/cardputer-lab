"""The NVS reader decodes only allow-listed, written entries, and never leaks anything else.

Every fixture mixes Launcher's registry with secret-bearing records of the kinds found on a
real Cardputer: Wi-Fi passwords, Bluetooth key blobs, and erased copies of both.
"""

import json
import struct
import zlib

from nvs_builder import ERASED, I32, STR, U8, NvsBuilder, entry_header

from cardlab import nvs

WIFI_SECRET = b"WIFI-PASSWORD-SECRET-0123456789"
BLE_SECRET = b"BLE-IRK-SECRET-" + bytes(range(16))
OLD_SECRET = b"ERASED-OLD-SECRET"
SECRETS = [WIFI_SECRET, BLE_SECRET, OLD_SECRET]


def forged_link(ns_index: int, app: str, label: str) -> bytes:
    """A CRC-valid l_apps header plus value: what a slot-by-slot walk would mistake for an entry."""
    raw = label.encode() + b"\x00"
    data = struct.pack("<HHI", len(raw), 0xFFFF, zlib.crc32(raw, 0xFFFFFFFF))
    return entry_header(ns_index, STR, 2, f"s_{app}", data) + raw.ljust(32, b"\xff")


def device_like() -> NvsBuilder:
    b = NvsBuilder()
    b.namespace("launcher")
    b.integer("launcher", "LauncherOnKey", I32, -1)
    b.string("launcher", "wui_pwd", WIFI_SECRET)
    b.namespace("l_wifi")
    b.string("l_wifi", "p_0000ABCD", WIFI_SECRET)
    b.string("l_wifi", "p_0000ABCD", WIFI_SECRET, state=ERASED)
    b.namespace("bt_config.conf")
    b.blob_data("bt_config.conf", "bt_cfg_key0", BLE_SECRET * 3)
    b.blob_data("bt_config.conf", "bt_cfg_key0", BLE_SECRET * 3, state=ERASED)
    b.namespace("l_apps")
    b.string("l_apps", "meshco", b"meshcore-cardputer-v")
    b.string("l_apps", "s_meshco", b"spiffs")
    b.string("l_apps", "s_meshco", OLD_SECRET, state=ERASED)
    b.string("l_apps", "bitpir", b"bit_pirate_18_cardpu")
    b.string("l_apps", "s_bitpir", b"spiffs")
    return b


def leaks(text: str) -> list[bytes]:
    return [s for s in SECRETS if s.decode("latin-1") in text or s.hex() in text]


def test_registry_links_are_read_from_written_entries_only() -> None:
    links = nvs.launcher_links(device_like().build())
    assert links == {
        "bitpir": {"spiffs": "spiffs", "fat": []},
        "meshco": {"spiffs": "spiffs", "fat": []},
    }
    assert leaks(json.dumps(links)) == []


def test_only_allow_listed_keys_of_the_named_namespace_are_decoded() -> None:
    image = device_like().build()
    assert nvs.read_values(image, "launcher", lambda key: key == "LauncherOnKey") == {
        "LauncherOnKey": -1
    }
    # The same reader never hands back a value its caller did not allow-list.
    everything = nvs.read_values(image, "launcher", lambda key: key != "wui_pwd")
    assert "wui_pwd" not in everything
    assert leaks(repr(everything)) == []


def test_a_key_pattern_in_another_namespace_is_ignored() -> None:
    b = device_like()
    b.string("l_wifi", "s_bitpir", b"mcdata")  # right key shape, wrong namespace
    assert nvs.launcher_links(b.build())["bitpir"]["spiffs"] == "spiffs"


def test_value_bytes_that_look_like_an_entry_are_never_parsed_as_one() -> None:
    # Regression for the 2026-12-01 incident: a walk that stepped through a record's
    # continuation slots one by one decoded fragments of secret values as entries.
    b = NvsBuilder()
    b.namespace("l_wifi")
    apps = b.namespace("l_apps")
    b.string("l_apps", "s_bitpir", b"spiffs")
    forged = forged_link(apps, "bitpir", "mcdata")
    slot_aligned = WIFI_SECRET.ljust(32, b"x") + forged  # the forgery starts on a slot boundary
    b.string("l_wifi", "p_written", slot_aligned)
    b.string("l_wifi", "p_erased", slot_aligned, state=ERASED)
    links = nvs.launcher_links(b.build())
    assert links == {"bitpir": {"spiffs": "spiffs", "fat": []}}


def test_an_entry_with_a_bad_header_crc_is_skipped() -> None:
    b = NvsBuilder()
    b.namespace("l_apps")
    b.string("l_apps", "s_bitpir", b"spiffs")
    image = bytearray(b.build())
    image[64 + 32 + 4] ^= 0x01  # the s_bitpir header's CRC field
    assert nvs.launcher_links(bytes(image)) == {}


def test_a_string_with_a_bad_data_crc_is_skipped() -> None:
    b = NvsBuilder()
    b.namespace("l_apps")
    b.string("l_apps", "s_bitpir", b"mcdata", crc=0x12345678)
    assert nvs.launcher_links(b.build()) == {}


def test_the_page_with_the_higher_sequence_number_wins() -> None:
    # Physical order and sequence order differ, as after NVS reclaims a page.
    b = NvsBuilder()
    b.new_page(sequence=7)
    b.pages.pop(0)  # keep only explicitly numbered pages
    b.namespace("l_apps")
    b.string("l_apps", "s_bitpir", b"bpdata")  # newer copy, first physical page
    b.new_page(sequence=3)
    b.string("l_apps", "s_bitpir", b"spiffs")  # older copy, second physical page
    assert nvs.launcher_links(b.build())["bitpir"]["spiffs"] == "bpdata"


def test_a_page_in_a_corrupt_state_is_ignored() -> None:
    b = NvsBuilder()
    b.namespace("l_apps")
    b.string("l_apps", "s_bitpir", b"mcdata")
    image = bytearray(b.build())
    image[0:4] = (0xFFFFFFF0).to_bytes(4, "little")  # PageState::CORRUPT
    assert nvs.launcher_links(bytes(image)) == {}


def test_fat_links_and_invalid_values_are_reported_without_echoing_them() -> None:
    b = NvsBuilder()
    b.namespace("l_apps")
    b.string("l_apps", "f_bruce", b"vfs,sys")
    b.string("l_apps", "s_odd", b"bad label!" + OLD_SECRET)
    links = nvs.launcher_links(b.build())
    assert links["bruce"] == {"spiffs": None, "fat": ["vfs", "sys"]}
    assert links["odd"]["spiffs"] == "<invalid>"
    assert leaks(json.dumps(links)) == []


def test_empty_or_blank_partitions_have_no_links() -> None:
    assert nvs.launcher_links(b"\xff" * (5 * 4096)) == {}
    b = NvsBuilder()
    b.namespace("launcher")
    b.integer("launcher", "bootToApp", U8, 1)
    assert nvs.launcher_links(b.build()) == {}
