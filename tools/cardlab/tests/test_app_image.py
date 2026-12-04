import hashlib

import pytest

from cardlab.app_image import AppImageError, parse_esp_image

from builders import ESP32S3_CHIP_ID, ImageSpec, app_image, bootloader_image, esp_image


def test_valid_app_image_reports_checksum_hash_and_description() -> None:
    blob = app_image(version="v0.5.0", project="meshcore_cardputer")
    image = parse_esp_image(blob + b"\xff" * 4096)

    assert image.chip_id == ESP32S3_CHIP_ID
    assert image.segment_count == 2
    assert image.checksum_valid is True
    assert image.sha256_valid is True
    assert image.length == len(blob)
    assert image.description is not None
    assert image.description.version == "v0.5.0"
    assert image.description.project_name == "meshcore_cardputer"
    assert image.description.idf_version == "v4.4.7"


def test_bootloader_image_has_no_app_description() -> None:
    image = parse_esp_image(bootloader_image(), expect_app_description=False)
    assert image.checksum_valid is True
    assert image.description is None


def test_corrupted_segment_fails_checksum_and_hash() -> None:
    blob = bytearray(app_image())
    blob[200] ^= 0x10
    image = parse_esp_image(bytes(blob))
    assert image.checksum_valid is False
    assert image.sha256_valid is False


def test_image_without_appended_hash_reports_none() -> None:
    image = parse_esp_image(esp_image(ImageSpec(segments=[(0x0, b"x" * 64)], hash_appended=False)))
    assert image.checksum_valid is True
    assert image.sha256_valid is None


def test_erased_region_is_reported_as_empty() -> None:
    with pytest.raises(AppImageError, match="erased"):
        parse_esp_image(b"\xff" * 4096)


def test_wrong_magic_is_an_error() -> None:
    with pytest.raises(AppImageError, match="magic"):
        parse_esp_image(b"\x00" * 4096)


def test_truncated_image_is_an_error() -> None:
    blob = app_image()
    with pytest.raises(AppImageError, match="truncated"):
        parse_esp_image(blob[: len(blob) // 2])


def test_absurd_segment_count_is_an_error() -> None:
    blob = bytearray(app_image())
    blob[1] = 200
    with pytest.raises(AppImageError):
        parse_esp_image(bytes(blob))


def test_corrupted_appended_hash_only_fails_sha256() -> None:
    blob = bytearray(app_image())
    blob[-1] ^= 0x01
    image = parse_esp_image(bytes(blob))
    assert image.checksum_valid is True
    assert image.sha256_valid is False
    assert image.valid is False


@pytest.mark.parametrize("flag", [2, 3, 0xFF])
def test_any_nonzero_hash_flag_means_a_hash_is_appended(flag: int) -> None:
    # ESP-IDF v4.4.7 esp_image_format.c (process_image_header, process_appended_hash_and_sig)
    # tests hash_appended as a boolean, and its digest covers the header, flag included.
    blob = bytearray(app_image())
    blob[23] = flag  # the digest was computed with the flag at 1, so it no longer matches
    image = parse_esp_image(bytes(blob))
    assert image.sha256_valid is False
    assert image.valid is False


def test_a_nonzero_hash_flag_with_its_own_digest_is_valid() -> None:
    blob = bytearray(app_image())
    blob[23] = 3
    end = len(blob) - 32
    blob[end:] = hashlib.sha256(bytes(blob[:end])).digest()
    image = parse_esp_image(bytes(blob))
    assert image.sha256_valid is True
    assert image.length == len(blob)
