import hashlib

import pytest

from cardlab.ed25519 import expand_seed, public_key_from_expanded

# RFC 8032 section 7.1, TEST 1 and TEST 2 (secret seed -> public key).
RFC8032_VECTORS = [
    (
        "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
    ),
    (
        "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
    ),
]


@pytest.mark.parametrize(("seed_hex", "public_hex"), RFC8032_VECTORS)
def test_public_key_from_expanded_matches_rfc8032(seed_hex: str, public_hex: str) -> None:
    expanded = expand_seed(bytes.fromhex(seed_hex))
    assert public_key_from_expanded(expanded) == bytes.fromhex(public_hex)


def test_expand_seed_is_clamped_sha512_like_orlp_ed25519() -> None:
    seed = bytes(range(32))
    digest = bytearray(hashlib.sha512(seed).digest())
    digest[0] &= 248
    digest[31] &= 63
    digest[31] |= 64
    assert expand_seed(seed) == bytes(digest)


def test_only_the_scalar_half_determines_the_public_key() -> None:
    expanded = expand_seed(bytes(32))
    other_prefix = expanded[:32] + bytes(32)
    assert public_key_from_expanded(expanded) == public_key_from_expanded(other_prefix)


@pytest.mark.parametrize("length", [0, 31, 63, 65])
def test_rejects_wrong_lengths(length: int) -> None:
    with pytest.raises(ValueError, match="64"):
        public_key_from_expanded(bytes(length))
