"""Just enough Ed25519 to check that a stored MeshCore key pair is self-consistent.

MeshCore stores the *expanded* private key used by orlp/ed25519: the SHA-512 of the
seed with the first half clamped into a scalar. The seed itself is not kept, so the
only way to check the stored public key offline is to multiply the base point by
that scalar. This module implements that one operation, following RFC 8032 section 5.1
(extended homogeneous coordinates). It is not constant-time and must never be used to
sign anything; it only runs offline on data the owner already holds.
"""

import hashlib

_P = 2**255 - 19
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_BASE_Y = (4 * pow(5, _P - 2, _P)) % _P

type _Point = tuple[int, int, int, int]


def _recover_x(y: int, sign: int) -> int:
    x2 = (y * y - 1) * pow(_D * y * y + 1, _P - 2, _P)
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P != 0:
        x = (x * pow(2, (_P - 1) // 4, _P)) % _P
    if x & 1 != sign:
        x = _P - x
    return x


_BASE_X = _recover_x(_BASE_Y, 0)
_BASE: _Point = (_BASE_X, _BASE_Y, 1, (_BASE_X * _BASE_Y) % _P)
_IDENTITY: _Point = (0, 1, 1, 0)


def _add(p: _Point, q: _Point) -> _Point:
    a = (p[1] - p[0]) * (q[1] - q[0]) % _P
    b = (p[1] + p[0]) * (q[1] + q[0]) % _P
    c = 2 * p[3] * q[3] * _D % _P
    d = 2 * p[2] * q[2] % _P
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _scalar_mult(scalar: int, point: _Point) -> _Point:
    result = _IDENTITY
    while scalar:
        if scalar & 1:
            result = _add(result, point)
        point = _add(point, point)
        scalar >>= 1
    return result


def _encode(point: _Point) -> bytes:
    z_inv = pow(point[2], _P - 2, _P)
    x = point[0] * z_inv % _P
    y = point[1] * z_inv % _P
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def expand_seed(seed: bytes) -> bytes:
    """Return the 64-byte expanded private key orlp/ed25519 derives from a 32-byte seed."""
    if len(seed) != 32:
        raise ValueError("an Ed25519 seed is 32 bytes")
    expanded = bytearray(hashlib.sha512(seed).digest())
    expanded[0] &= 248
    expanded[31] &= 63
    expanded[31] |= 64
    return bytes(expanded)


def public_key_from_expanded(expanded_private_key: bytes) -> bytes:
    """Return the 32-byte public key for a 64-byte expanded Ed25519 private key."""
    if len(expanded_private_key) != 64:
        raise ValueError("an expanded Ed25519 private key is 64 bytes")
    scalar = int.from_bytes(expanded_private_key[:32], "little")
    return _encode(_scalar_mult(scalar, _BASE))
