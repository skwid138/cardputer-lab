"""Work out which OTA app slot the ESP-IDF bootloader would boot from the otadata partition.

otadata holds two copies of esp_ota_select_entry_t, one per 4 KiB sector: ota_seq (u32),
seq_label[20], ota_state (u32), crc (u32, CRC-32 of ota_seq as ESP-IDF otatool.py computes
it). The bootloader picks the valid entry with the highest sequence and boots OTA slot
(seq - 1) % slot_count. With no valid entry it boots factory, or else the first OTA slot.
A bootloader built with app rollback first marks every PENDING_VERIFY entry ABORTED, so such
an entry is not booted (ESP-IDF v4.4.7 bootloader_utility.c,
bootloader_utility_get_selected_boot_partition).
"""

import struct
import zlib
from dataclasses import dataclass

_ENTRY = struct.Struct("<I20sII")
_SECTOR = 0x1000
_ERASED = 0xFFFFFFFF
_INVALID_STATES = {3, 4}  # ESP_OTA_IMG_INVALID, ESP_OTA_IMG_ABORTED
PENDING_VERIFY = 1  # ESP_OTA_IMG_PENDING_VERIFY


@dataclass(frozen=True)
class OtaSelection:
    slot: int | None
    sequence: int | None
    valid_entries: int
    # A valid entry with the selected sequence is PENDING_VERIFY: whether it boots depends
    # on the bootloader's rollback setting, which the image doesn't record.
    pending_verify: bool = False


def _valid_entry(raw: bytes) -> tuple[int, int] | None:
    """(sequence, state) of a valid entry, or None."""
    if len(raw) < _ENTRY.size:
        return None
    fields: tuple[int, bytes, int, int] = _ENTRY.unpack(raw[: _ENTRY.size])
    seq, _, state, crc = fields
    if seq == _ERASED or state in _INVALID_STATES:
        return None
    if zlib.crc32(struct.pack("<I", seq), _ERASED) & _ERASED != crc:
        return None
    return seq, state


def select_boot_slot(otadata: bytes, *, ota_slot_count: int) -> OtaSelection:
    entries = [_valid_entry(otadata[i * _SECTOR : i * _SECTOR + _ENTRY.size]) for i in (0, 1)]
    valid = [e for e in entries if e is not None]
    if ota_slot_count == 0:
        return OtaSelection(slot=None, sequence=None, valid_entries=len(valid))
    if not valid:
        return OtaSelection(slot=0, sequence=None, valid_entries=0)
    best = max(seq for seq, _ in valid)
    pending = any(state == PENDING_VERIFY for seq, state in valid if seq == best)
    return OtaSelection(
        slot=((best - 1) & _ERASED) % ota_slot_count,  # uint32_t arithmetic, as ESP-IDF
        sequence=best,
        valid_entries=len(valid),
        pending_verify=pending,
    )
