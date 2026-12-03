import pytest

from cardlab.otadata import select_boot_slot

from builders import ota_select_entry, otadata


def test_erased_otadata_boots_first_ota_slot() -> None:
    selection = select_boot_slot(otadata((None, None)), ota_slot_count=2)
    assert selection.slot == 0
    assert selection.valid_entries == 0


@pytest.mark.parametrize(
    ("sequences", "expected_slot"),
    [((1, None), 0), ((1, 2), 1), ((3, 2), 0), ((None, 4), 1)],
)
def test_highest_valid_sequence_selects_slot(
    sequences: tuple[int | None, int | None], expected_slot: int
) -> None:
    selection = select_boot_slot(otadata(sequences), ota_slot_count=2)
    assert selection.slot == expected_slot


def test_entry_with_bad_crc_is_ignored() -> None:
    blob = bytearray(otadata((1, 2)))
    blob[0x1000 + 28] ^= 0xFF  # corrupt the CRC of the sector holding sequence 2
    selection = select_boot_slot(bytes(blob), ota_slot_count=2)
    assert selection.slot == 0
    assert selection.valid_entries == 1


def test_entry_crc_matches_espidf_otatool_formula() -> None:
    # Pins the value of ESP-IDF otatool.py's formula for seq=1:
    # binascii.crc32(struct.pack("<I", seq), 0xFFFFFFFF) & 0xFFFFFFFF == 0x4743989A
    entry = ota_select_entry(1)
    assert entry[28:32] == bytes.fromhex("9a984347")


def test_no_ota_slots_means_no_selection() -> None:
    assert select_boot_slot(otadata((1, None)), ota_slot_count=0).slot is None


@pytest.mark.parametrize("state", [3, 4])  # ESP_OTA_IMG_INVALID, ESP_OTA_IMG_ABORTED
def test_invalid_or_aborted_entries_are_ignored(state: int) -> None:
    selection = select_boot_slot(otadata((1, 2), states=(0xFFFFFFFF, state)), ota_slot_count=2)
    assert (selection.slot, selection.valid_entries) == (0, 1)


@pytest.mark.parametrize(
    ("sequences", "states", "pending"),
    [
        ((1, 2), (0xFFFFFFFF, 1), True),  # the selected entry is pending verification
        ((2, 1), (1, 0xFFFFFFFF), True),
        ((1, 2), (1, 0xFFFFFFFF), False),  # only the older, unselected entry is pending
        ((1, 2), (0xFFFFFFFF, 2), False),  # ESP_OTA_IMG_VALID
        ((1, 2), (0xFFFFFFFF, 0), False),  # ESP_OTA_IMG_NEW: booted, then marked pending
    ],
)
def test_a_selected_entry_pending_verification_is_flagged(
    sequences: tuple[int, int], states: tuple[int, int], pending: bool
) -> None:
    selection = select_boot_slot(otadata(sequences, states=states), ota_slot_count=2)
    assert selection.slot == (max(sequences) - 1) % 2
    assert selection.pending_verify is pending


@pytest.mark.parametrize(("slots", "expected"), [(2, 1), (3, 0), (5, 0), (6, 3)])
def test_sequence_zero_wraps_as_the_bootloader_does(slots: int, expected: int) -> None:
    # ESP-IDF computes (uint32_t)(seq - 1) % count, so seq 0 maps from 0xFFFFFFFF.
    selection = select_boot_slot(otadata((0, None)), ota_slot_count=slots)
    assert selection.slot == expected
