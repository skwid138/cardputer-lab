"""The shared manifest corpus (``vectors/manifest-corpus``): the host checker's verdict per case.

The directory is a byte-identical copy of the Launcher fork's
``test/host/lifecycle/manifest-corpus``, where the device's own loader (``Library::loadManifest``
and ``parseManifest``, strict from the fork's ``feat/managed-fixed-slots-strict-manifest`` on) must
give the same verdicts. Each test pins the digest of its own copy's ``SHA256SUMS``, so a copy
changed without its pin fails; the two copies agree when the pins are equal, which no test
compares. The corpus's README says what the verdicts mean and how to re-sync the copies.
Synthetic data only.
"""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from cardlab import lifecycle
from cardlab.cli import main
from cardlab.lifecycle_cli import _NO_DECLARATION

CORPUS = Path(__file__).parent / "vectors/manifest-corpus"
# The digest of SHA256SUMS. The fork's test/host/lifecycle/test_lifecycle_manifest.inc pins the
# same value (kManifestCorpusSums): change both together, never one. Synced from the fork's copy
# at skwid138/Launcher 0d6440e7ffbac00329f0fa937a2757838e0e00c9.
CORPUS_SUMS = "c8703e1f1646e408b399c244ff54b1cde5ae84cd7b82d8e4ad866a8a202868a8"
OWN_FILES = {"README.md", "cases.tsv", ".gitattributes", "SHA256SUMS"}


def _cases() -> list[tuple[str, str, str, str]]:
    rows = []
    for line in (CORPUS / "cases.tsv").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            file, app_dir, verdict, name, _what = line.split("\t")
            rows.append((file, app_dir, verdict, name))
    return rows


CASES = _cases()


def verdict_of(raw: bytes, app_dir: str) -> tuple[str, dict[str, Any] | None]:
    """The verdict from the calls ``pkg check`` makes, in its order: strict UTF-8, the manifest
    rules (with the package directory), then the claims and the managed data slot's shape."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return "refuse", None
    if lifecycle.manifest_problems(text, app_dir):
        return "refuse", None
    doc = json.loads(text)
    admits = not lifecycle.admission_refusals(doc["admission"])
    admits = admits and not lifecycle.data_shape_problems(doc)
    return ("admit" if admits else "load"), doc


def test_the_corpus_is_the_pinned_one_and_intact() -> None:
    sums = (CORPUS / "SHA256SUMS").read_bytes()
    assert hashlib.sha256(sums).hexdigest() == CORPUS_SUMS
    listed = {"SHA256SUMS"}
    for line in sums.decode("ascii").splitlines():
        digest, name = line.split("  ", 1)
        assert hashlib.sha256((CORPUS / name).read_bytes()).hexdigest() == digest, name
        listed.add(name)
    # Every file in the directory is listed, so nothing in it goes unchecked.
    assert {p.name for p in CORPUS.iterdir()} == listed


def test_every_case_file_is_in_the_table_once() -> None:
    files = [file for file, *_ in CASES]
    assert len(files) == len(set(files))
    assert set(files) == {p.name for p in CORPUS.iterdir()} - OWN_FILES
    verdicts = [verdict for _, _, verdict, _ in CASES]
    assert set(verdicts) == {"admit", "load", "refuse"}
    assert len(CASES) >= 128
    assert verdicts.count("refuse") >= 100
    assert verdicts.count("admit") >= 16


@pytest.mark.parametrize(("file", "app_dir", "verdict", "name"), CASES, ids=[c[0] for c in CASES])
def test_the_checker_gives_the_corpus_verdict(
    file: str, app_dir: str, verdict: str, name: str
) -> None:
    got, doc = verdict_of((CORPUS / file).read_bytes(), app_dir)
    assert got == verdict
    if doc is not None:
        # The name both readers must read, byte for byte.
        assert doc["name"].encode("utf-8").hex() == name


@pytest.mark.parametrize(("file", "app_dir", "verdict", "name"), CASES, ids=[c[0] for c in CASES])
def test_pkg_check_reports_the_corpus_verdict(
    capsys: pytest.CaptureFixture[str], file: str, app_dir: str, verdict: str, name: str
) -> None:
    """The command itself: it reads the file's bytes, and without a declaration it never passes,
    so only its problems tell an admitted manifest (that one alone) from the others."""
    code = main(["pkg", "check", str(CORPUS / file), "--dir-name", app_dir])
    report = json.loads(capsys.readouterr().out)
    assert code == 1
    assert report["version"] == 1
    assert report["passed"] is False
    problems = report["problems"]
    if verdict == "admit":
        assert problems == [_NO_DECLARATION]
        assert report["claims_admitted"] is True
    else:
        assert problems
        assert problems != [_NO_DECLARATION]
    if verdict == "refuse":
        # A refused manifest is never read for its claims.
        assert report["claims_admitted"] is False
