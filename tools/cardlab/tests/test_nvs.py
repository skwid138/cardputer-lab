"""The NVS reader decodes only allow-listed, written entries, never leaks anything else, and
reports every way the result could be incomplete instead of guessing.

Every fixture mixes Launcher's registry with secret-bearing records of the kinds found on a
real Cardputer: Wi-Fi passwords, Bluetooth key blobs, and erased copies of both.
"""

import json
import struct
import zlib

import pytest
from nvs_builder import EMPTY, ERASED, I32, ILLEGAL, STR, U8, NvsBuilder, entry_header

from cardlab import nvs

WIFI_SECRET = b"WIFI-PASSWORD-SECRET-0123456789"
BLE_SECRET = b"BLE-IRK-SECRET-" + bytes(range(16))
OLD_SECRET = b"ERASED-OLD-SECRET"
SECRETS = [WIFI_SECRET, BLE_SECRET, OLD_SECRET]
PAGE = 4096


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
    b.string("l_apps", "n_meshco", b"0000beef")
    b.string("l_apps", "bitpir", b"bit_pirate_18_cardpu")
    b.string("l_apps", "s_bitpir", b"spiffs")
    b.string("l_apps", "n_bitpir", b"0000cafe")
    return b


DEVICE_APPS = {
    "bitpir": {"registered": True, "spiffs": "spiffs", "fat": []},
    "meshco": {"registered": True, "spiffs": "spiffs", "fat": []},
}


def leaks(text: str) -> list[bytes]:
    return [s for s in SECRETS if s.decode("latin-1") in text or s.hex() in text]


def everything(registry: nvs.Registry) -> str:
    return json.dumps([registry.apps, registry.problems])


def registry_of(builder: NvsBuilder) -> nvs.Registry:
    return nvs.launcher_registry(builder.build())


def with_apps() -> NvsBuilder:
    b = NvsBuilder()
    b.namespace("l_wifi")
    b.namespace("l_apps")
    b.string("l_apps", "bitpir", b"bit_pirate_18_cardpu")
    return b


def test_the_registry_is_established_from_written_entries_only() -> None:
    registry = registry_of(device_like())
    assert registry.established
    assert registry.found
    assert registry.apps == DEVICE_APPS
    assert leaks(everything(registry)) == []


def test_only_allow_listed_keys_of_the_named_namespace_are_decoded() -> None:
    image = device_like().build()
    result = nvs.scan(image, "launcher", lambda key: key == "LauncherOnKey")
    assert result.values == {"LauncherOnKey": -1}
    assert result.established
    # The same reader never hands back a value its caller did not allow-list.
    rest = nvs.scan(image, "launcher", lambda key: key != "wui_pwd")
    assert "wui_pwd" not in rest.values
    assert leaks(repr(rest)) == []


def test_a_key_pattern_in_another_namespace_is_ignored() -> None:
    b = device_like()
    b.string("l_wifi", "s_bitpir", b"mcdata")  # right key shape, wrong namespace
    registry = registry_of(b)
    assert registry.established
    assert registry.apps["bitpir"]["spiffs"] == "spiffs"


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
    registry = registry_of(b)
    assert registry.established
    assert registry.apps == {"bitpir": {"registered": False, "spiffs": "spiffs", "fat": []}}


def test_fat_links_and_backup_numbers_are_read() -> None:
    b = with_apps()
    b.string("l_apps", "f_bitpir", b"vfs,sys")
    b.string("l_apps", "n_bitpir", b"0000cafe")
    registry = registry_of(b)
    assert registry.established
    assert registry.apps == {"bitpir": {"registered": True, "spiffs": None, "fat": ["vfs", "sys"]}}


def test_a_missing_registry_namespace_is_established_as_empty() -> None:
    b = NvsBuilder()
    b.namespace("launcher")
    b.integer("launcher", "bootToApp", U8, 1)
    registry = registry_of(b)
    assert registry.established
    assert not registry.found
    assert registry.apps == {}
    blank = nvs.launcher_registry(b"\xff" * (5 * PAGE))
    assert blank.established
    assert not blank.found


# --- Anything that leaves the registry uncertain is a problem, never a smaller registry ---


def test_an_entry_with_a_bad_header_crc_is_a_problem() -> None:
    b = with_apps()
    b.string("l_apps", "s_bitpir", b"spiffs")
    image = bytearray(b.build())
    image[64 + 4 * 32 + 4] ^= 0x01  # slot 4, the s_bitpir header's CRC field
    registry = nvs.launcher_registry(bytes(image))
    # Without a trustworthy span, its value slot can't be told from a header either.
    assert registry.problems == (
        "page 0 slot 4: header fails its CRC",
        "page 0 slot 5: header fails its CRC",
    )
    assert registry.apps == {"bitpir": {"registered": True, "spiffs": None, "fat": []}}


def test_a_damaged_entry_in_an_unrelated_namespace_is_still_a_problem() -> None:
    # Its namespace byte is covered by the CRC that failed, so it can't be ruled out.
    b = with_apps()
    b.string("l_wifi", "p_0000ABCD", WIFI_SECRET)
    image = bytearray(b.build())
    image[64 + 4 * 32 + 4] ^= 0x01
    registry = nvs.launcher_registry(bytes(image))
    assert not registry.established
    assert leaks(everything(registry)) == []


def test_a_string_with_a_bad_data_crc_is_a_problem() -> None:
    b = with_apps()
    b.string("l_apps", "s_bitpir", b"mcdata", crc=0x12345678)
    registry = registry_of(b)
    assert registry.problems == ("s_bitpir: undecodable value",)
    assert registry.apps["bitpir"]["spiffs"] is None


def test_a_string_without_its_terminator_is_a_problem() -> None:
    # Its CRC is valid, but dropping the "terminator" would read spiffsX as spiffs.
    b = with_apps()
    b.string("l_apps", "s_bitpir", b"spiffsX", terminated=False)
    assert registry_of(b).problems == ("s_bitpir: undecodable value",)


def test_a_torn_string_write_is_a_problem() -> None:
    # ESP-IDF marks the header written before it writes the value slots.
    b = with_apps()
    b.string("l_apps", "s_bitpir", b"mcdata", continuation=EMPTY)
    assert registry_of(b).problems == ("s_bitpir: undecodable value",)


def test_a_registry_value_of_the_wrong_type_is_a_problem() -> None:
    b = with_apps()
    b.integer("l_apps", "s_bitpir", I32, 7)
    assert registry_of(b).problems == ("s_bitpir: not a string",)


def test_an_entry_in_an_invalid_state_is_a_problem() -> None:
    b = with_apps()
    b.raw_slots(ILLEGAL, [entry_header(2, U8, 1, "s_bitpir", b"\xff" * 8)])
    assert registry_of(b).problems == ("page 0 slot 4: invalid entry state",)


def test_an_entry_with_an_impossible_span_is_a_problem() -> None:
    b = with_apps()
    b.raw_slots(0b10, [entry_header(2, STR, 0, "s_bitpir", b"\xff" * 8)])
    assert registry_of(b).problems == ("page 0 slot 4: impossible span",)


def test_disagreeing_written_copies_are_a_problem_whatever_the_page_order() -> None:
    # A write interrupted between storing the new copy and erasing the old leaves both.
    b = with_apps()
    b.string("l_apps", "s_bitpir", b"spiffs")
    b.new_page(sequence=7)
    b.string("l_apps", "s_bitpir", b"mcdata")
    registry = registry_of(b)
    assert registry.problems == ("s_bitpir: written copies disagree",)
    assert registry.apps["bitpir"]["spiffs"] is None


def test_identical_copies_on_a_page_being_reclaimed_agree() -> None:
    b = with_apps()
    b.string("l_apps", "s_bitpir", b"spiffs")
    b.new_page(sequence=3)
    b.string("l_apps", "s_bitpir", b"spiffs")
    registry = registry_of(b)
    assert registry.established
    assert registry.apps["bitpir"]["spiffs"] == "spiffs"


@pytest.mark.parametrize(
    ("offset", "value", "problem"),
    [
        (0, 0xFFFFFFF0, "page 0: not readable (state 0xfffffff0)"),  # PageState::CORRUPT
        (28, 0x12345678, "page 0: header fails its CRC"),
    ],
    ids=["corrupt-state", "header-crc"],
)
def test_an_unreadable_page_is_a_problem(offset: int, value: int, problem: str) -> None:
    b = with_apps()
    b.string("l_apps", "s_bitpir", b"spiffs")
    image = bytearray(b.build())
    image[offset : offset + 4] = value.to_bytes(4, "little")
    registry = nvs.launcher_registry(bytes(image))
    assert registry.problems == (problem,)
    assert registry.apps == {}


def test_a_namespace_defined_twice_is_a_problem() -> None:
    b = with_apps()
    b.raw_slots(0b10, [entry_header(0, U8, 1, "l_apps", bytes([9]) + b"\xff" * 7)])
    registry = registry_of(b)
    assert registry.problems == ("namespace l_apps: defined with more than one index",)
    assert not registry.found


def test_a_namespace_index_shared_with_another_is_a_problem() -> None:
    b = with_apps()
    b.raw_slots(0b10, [entry_header(0, U8, 1, "l_other", bytes([2]) + b"\xff" * 7)])
    assert registry_of(b).problems == ("namespace l_apps: index shared with another namespace",)


def test_invalid_link_values_are_problems_and_never_echoed() -> None:
    b = with_apps()
    b.string("l_apps", "s_bitpir", b"bad label!" + OLD_SECRET)
    b.string("l_apps", "f_bitpir", b"vfs," + OLD_SECRET + b" x")
    b.string("l_apps", "s_meshco", b"one,two")
    registry = registry_of(b)
    assert registry.problems == (
        "f_bitpir: not a partition label",
        "s_bitpir: not a partition label",
        "s_meshco: not a partition label",
    )
    assert leaks(everything(registry)) == []
