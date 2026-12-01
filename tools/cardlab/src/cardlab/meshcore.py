"""Redacted summary of zbruceli MeshCore node data held in a SPIFFS volume.

File layouts (zbruceli/meshcore_cardputer v0.5.0 on MeshCore 1.18.0, examples/companion_radio
DataStore.cpp): ``/identity/_main.id`` is 96 raw bytes, the public key then the expanded
Ed25519 private key; ``/contacts3`` holds 152-byte records; ``/channels2`` holds 68-byte
records (4 unused bytes, a 32-byte name, a 32-byte secret).

Only derived facts leave this module: presence, sizes, counts, a short public-key prefix,
and verdicts (key-pair consistency, expected-prefix match). Per-file digests are used only
inside ``compare`` and are never reported, because digests of low-entropy files (prefs
holding a PIN, channels derived from names) could confirm guesses. Key material, channel names and
secrets, contact data and unrecognised file names are never returned.
"""

import hashlib
from typing import Any

from cardlab.ed25519 import public_key_from_expanded
from cardlab.spiffs import SpiffsFile, SpiffsVolume

IDENTITY = "/identity/_main.id"
CONTACTS = "/contacts3"
CHANNELS = "/channels2"
_IDENTITY_SIZE = 96
_CONTACT_RECORD = 152
_CHANNEL_RECORD = 68
_PUBLIC_PREFIX_BYTES = 4

# Files the firmware is known to write; their names are safe to report.
KNOWN_FILES = frozenset(
    {
        IDENTITY,
        CONTACTS,
        CHANNELS,
        "/prefs.json",
        "/prefs",
        "/msgs",
        "/quick",
        "/contacts",
        "/channels",
        "/new_prefs",
        "/prefs.tmp",
        "/msgs.tmp",
        "/quick.tmp",
    }
)


def looks_like_meshcore(volume: SpiffsVolume) -> bool:
    return any(f.name == IDENTITY for f in volume.files)


def public_key_prefix(volume: SpiffsVolume) -> str | None:
    identity = _by_name(volume).get(IDENTITY)
    if identity is None or len(identity.data) != _IDENTITY_SIZE:
        return None
    return identity.data[:_PUBLIC_PREFIX_BYTES].hex()


def file_digests(volume: SpiffsVolume) -> dict[str, str]:
    """SHA-256 per known file, for comparing two images without exposing contents."""
    return {
        f.name: hashlib.sha256(f.data).hexdigest() for f in volume.files if f.name in KNOWN_FILES
    }


def _by_name(volume: SpiffsVolume) -> dict[str, SpiffsFile]:
    return {f.name: f for f in volume.files}


def _identity_summary(identity: SpiffsFile | None, expected_prefix: str | None) -> dict[str, Any]:
    if identity is None:
        return {"present": False}
    summary: dict[str, Any] = {
        "present": True,
        "size": identity.size,
        "size_valid": identity.size == _IDENTITY_SIZE and not identity.problems,
        "keypair_consistent": None,
        "public_key_prefix": None,
        "matches_expected_prefix": None,
    }
    if summary["size_valid"]:
        public, expanded = identity.data[:32], identity.data[32:]
        summary["keypair_consistent"] = public_key_from_expanded(expanded) == public
        summary["public_key_prefix"] = public[:_PUBLIC_PREFIX_BYTES].hex()
        if expected_prefix is not None:
            # Compared against the full key in memory; only the verdict leaves this module.
            summary["matches_expected_prefix"] = public.hex().startswith(expected_prefix.lower())
    return summary


def _records(spiffs_file: SpiffsFile | None, record_size: int) -> dict[str, Any]:
    if spiffs_file is None:
        return {"present": False}
    return {
        "present": True,
        "size": spiffs_file.size,
        "records": spiffs_file.size // record_size,
        "size_valid": spiffs_file.size % record_size == 0 and not spiffs_file.problems,
    }


def summarize(volume: SpiffsVolume, *, expected_prefix: str | None = None) -> dict[str, Any]:
    files = _by_name(volume)
    channels = files.get(CHANNELS)
    channel_summary = _records(channels, _CHANNEL_RECORD)
    if channels is not None:
        slots = [
            channels.data[i : i + _CHANNEL_RECORD]
            for i in range(0, len(channels.data) - _CHANNEL_RECORD + 1, _CHANNEL_RECORD)
        ]
        channel_summary["configured"] = sum(1 for slot in slots if any(slot[36:68]))

    inventory = [
        {
            "name": f.name,
            "size": f.size,
            "problems": f.problems,
        }
        for f in volume.files
        if f.name in KNOWN_FILES
    ]
    others = [f for f in volume.files if f.name not in KNOWN_FILES]
    return {
        "identity": _identity_summary(files.get(IDENTITY), expected_prefix),
        "contacts": _records(files.get(CONTACTS), _CONTACT_RECORD),
        "channels": channel_summary,
        "files": inventory,
        "other_files": {"count": len(others), "bytes": sum(f.size for f in others)},
    }
