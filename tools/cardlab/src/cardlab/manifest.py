"""The firmware manifest (``manifests/firmware.toml``): declarative firmware definitions in Git.

It pins each firmware's release binary (source, size, SHA-256), states what Launcher 3.0.0
creates when it installs it and what the firmware mounts at runtime, and keeps two separate
records: a **source assessment** (what upstream source and the image say) and **hardware
validation** records (what was observed on the lab's device, with scope and date).

Loading is strict and fails closed: unknown keys, missing fields, malformed digests or sizes,
an upstream digest that disagrees with the pinned SHA-256, or an invalid resident layout are all
reported together, and nothing is returned. Downloaded binaries never live here; they go in an
ignored cache (``cardlab fw fetch``).
"""

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from cardlab import launcher
from cardlab.partitions import Partition, layout_problems, subtype_code, type_code

SCHEMA = 1
MANIFEST_RELATIVE = Path("manifests") / "firmware.toml"

_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,47}")
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,47}")
_ASSET = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,127}\.bin")
_LABEL = re.compile(r"[A-Za-z0-9_.-]{1,15}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_COMMIT = re.compile(r"[0-9a-f]{40}")
_REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")

FILESYSTEMS = ("spiffs", "littlefs", "fat")
LOCATE = ("label", "first-of-subtype")
FORMAT_ON_FAIL = ("never", "at-boot", "on-demand")
VERDICTS = ("safe", "conditional", "unsafe", "unassessed")
HW_RESULTS = ("passed", "partial", "failed")
FORMATS = ("merged", "app-only")


class ManifestError(ValueError):
    """The manifest cannot be used. ``problems`` lists every reason found."""

    def __init__(self, path: Path, problems: list[str]) -> None:
        super().__init__(f"{path}: " + "; ".join(problems))
        self.path = path
        self.problems = problems


@dataclass(frozen=True)
class Source:
    repo: str
    tag: str
    commit: str
    asset: str
    url: str
    size: int
    sha256: str  # the pinned digest every copy must match ("local SHA-256")
    upstream_digest: str  # as the release publishes it ("sha256:<hex>"), or "none"


@dataclass(frozen=True)
class Install:
    """What Launcher 3.0.0 creates when it installs the firmware from SD."""

    app_slot: int
    data: tuple[launcher.DataRequest, ...]


@dataclass(frozen=True)
class Mount:
    """A filesystem the firmware mounts at runtime, and how it finds its partition."""

    filesystem: str
    locate: str  # label, or first-of-subtype (whatever its label)
    label: str | None
    subtype: str | None
    format_on_fail: str
    evidence: str


@dataclass(frozen=True)
class Assessment:
    """Source assessment: upstream code and the release image, never hardware."""

    verdict: str | None
    date: str
    summary: str
    conditions: tuple[str, ...]
    sources: tuple[str, ...]


@dataclass(frozen=True)
class HardwareRecord:
    """A physical observation on the lab's device, bounded by its scope."""

    date: str
    layout: str
    result: str
    scope: tuple[str, ...]
    not_validated: tuple[str, ...]
    open_issues: tuple[str, ...]
    evidence: str


@dataclass(frozen=True)
class Firmware:
    id: str
    name: str
    version: str
    license: str
    chip: str
    board: str
    format: str
    sd: bool
    source: Source
    install: Install | None
    mounts: tuple[Mount, ...]
    assessment: Assessment | None
    hardware: tuple[HardwareRecord, ...]

    @property
    def key(self) -> str:
        return f"{self.id}@{self.version}"

    @property
    def sd_path(self) -> str:
        """Where the firmware library keeps it on the SD card, relative to the card's root."""
        return f"firmware/{self.id}/{self.version}/{self.source.asset}"


@dataclass(frozen=True)
class Layout:
    """The resident layout guests are assessed against."""

    name: str
    description: str
    launcher: str
    resident: str
    resident_data: str
    flash_size: int
    partitions: tuple[Partition, ...]


@dataclass(frozen=True)
class Manifest:
    path: Path
    layout: Layout
    firmware: tuple[Firmware, ...]

    def role(self, firmware: Firmware) -> str:
        if firmware.id == self.layout.launcher:
            return "launcher"
        return "resident" if firmware.id == self.layout.resident else "guest"

    def select(self, spec: str) -> Firmware:
        """``id`` or ``id@version``. A bare id must name exactly one version."""
        ident, _, version = spec.partition("@")
        matches = [f for f in self.firmware if f.id == ident and version in ("", f.version)]
        if not matches:
            raise KeyError(f"{spec} is not in the manifest")
        if len(matches) > 1:
            versions = ", ".join(f.version for f in matches)
            raise KeyError(f"{spec} has several versions ({versions}); name one as {ident}@VERSION")
        return matches[0]

    def by_sha256(self, digest: str) -> Firmware | None:
        return next((f for f in self.firmware if f.source.sha256 == digest), None)


def find_manifest(start: Path) -> Path | None:
    """The nearest ``manifests/firmware.toml`` at or above ``start``."""
    for directory in (start, *start.parents):
        candidate = directory / MANIFEST_RELATIVE
        if candidate.is_file():
            return candidate
    return None


class _Reader:
    """Reads one table, collecting problems instead of raising, and rejecting unknown keys."""

    def __init__(self, table: Any, where: str, problems: list[str]) -> None:
        self.table: dict[str, Any] = table if isinstance(table, dict) else {}
        self.where = where
        self.problems = problems
        self.seen: set[str] = set()
        if not isinstance(table, dict):
            problems.append(f"{where} must be a table")

    def _get(self, key: str, required: bool) -> Any:
        self.seen.add(key)
        if key not in self.table:
            if required:
                self.problems.append(f"{self.where}.{key} is missing")
            return None
        return self.table[key]

    def string(
        self, key: str, pattern: re.Pattern[str] | None = None, *, required: bool = True
    ) -> str:
        value = self._get(key, required)
        if value is None:
            return ""
        if not isinstance(value, str) or not value.strip():
            self.problems.append(f"{self.where}.{key} must be a non-empty string")
            return ""
        if pattern is not None and not pattern.fullmatch(value):
            self.problems.append(f"{self.where}.{key} is malformed: {value!r}")
            return ""
        return value

    def choice(self, key: str, options: tuple[str, ...], *, required: bool = True) -> str:
        value = self.string(key, required=required)
        if value and value not in options:
            self.problems.append(f"{self.where}.{key} must be one of {', '.join(options)}")
            return ""
        return value

    def integer(self, key: str) -> int:
        value = self._get(key, True)
        if value is None:
            return 0
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            self.problems.append(f"{self.where}.{key} must be a positive integer")
            return 0
        return value

    def boolean(self, key: str) -> bool:
        value = self._get(key, True)
        if value is not None and not isinstance(value, bool):
            self.problems.append(f"{self.where}.{key} must be true or false")
        return value is True

    def strings(self, key: str, *, non_empty: bool = False) -> tuple[str, ...]:
        value = self._get(key, non_empty)
        if value is None:
            return ()
        if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
            self.problems.append(f"{self.where}.{key} must be a list of non-empty strings")
            return ()
        if non_empty and not value:
            self.problems.append(f"{self.where}.{key} must not be empty")
        return tuple(value)

    def tables(self, key: str, *, required: bool = False) -> list[Any]:
        value = self._get(key, required)
        if value is None:
            return []
        if not isinstance(value, list):
            self.problems.append(f"{self.where}.{key} must be an array of tables")
            return []
        return value

    def sub(self, key: str, *, required: bool = True) -> "_Reader | None":
        value = self._get(key, required)
        return None if value is None else _Reader(value, f"{self.where}.{key}", self.problems)

    def done(self) -> None:
        for key in sorted(set(self.table) - self.seen):
            self.problems.append(f"{self.where}.{key} is not a known field")


def _url_problem(url: str, asset: str) -> str | None:
    parts = urlsplit(url)
    if parts.scheme == "https" and parts.hostname:
        pass
    elif parts.scheme == "http" and parts.hostname in LOOPBACK_HOSTS:
        pass  # a local mirror or test server; the digest is still checked
    else:
        return "must be https (or http to a loopback host)"
    if not parts.path.endswith("/" + asset) or parts.query or parts.fragment:
        return f"must end in /{asset}, with no query"
    return None


def _source(r: _Reader) -> Source:
    asset = r.string("asset", _ASSET)
    url = r.string("url")
    if url and asset and (problem := _url_problem(url, asset)):
        r.problems.append(f"{r.where}.url {problem}")
    sha256 = r.string("sha256", _SHA256)
    upstream = r.string("upstream_digest")
    if upstream and upstream != "none":
        published = upstream.removeprefix("sha256:")
        if not upstream.startswith("sha256:") or not _SHA256.fullmatch(published):
            r.problems.append(f"{r.where}.upstream_digest must be sha256:<64 hex digits> or none")
        elif sha256 and published != sha256:
            r.problems.append(f"{r.where}.upstream_digest disagrees with the pinned sha256")
    source = Source(
        repo=r.string("repo", _REPO),
        tag=r.string("tag"),
        commit=r.string("commit", _COMMIT),
        asset=asset,
        url=url,
        size=r.integer("size"),
        sha256=sha256,
        upstream_digest=upstream,
    )
    r.done()
    return source


def _install(r: _Reader) -> Install:
    app_slot = r.integer("app_slot")
    if app_slot % launcher.APP_ALIGN:
        r.problems.append(f"{r.where}.app_slot must be a multiple of 64 KiB")
    data = []
    for index, entry in enumerate(r.tables("data")):
        d = _Reader(entry, f"{r.where}.data[{index}]", r.problems)
        label = d.string("label", _LABEL)
        fs = d.choice("subtype", FILESYSTEMS)
        raw = d._get("size", True)
        size: int | str = 0
        if raw == launcher.USE_REMAINING or (
            isinstance(raw, int) and not isinstance(raw, bool) and raw > 0
        ):
            size = raw
        elif raw is not None:
            d.problems.append(
                f"{d.where}.size must be a positive integer or {launcher.USE_REMAINING}"
            )
        d.done()
        if fs:
            data.append(launcher.DataRequest(label, launcher.subtype_of(fs), size))
    r.done()
    return Install(app_slot, tuple(data))


def _mount(r: _Reader) -> Mount:
    locate = r.choice("locate", LOCATE)
    label = r.string("label", _LABEL, required=locate == "label")
    subtype = r.choice("subtype", FILESYSTEMS, required=locate == "first-of-subtype")
    if locate == "label" and subtype:
        r.problems.append(f"{r.where}.subtype applies only to locate = first-of-subtype")
    if locate == "first-of-subtype" and label:
        r.problems.append(f"{r.where}.label applies only to locate = label")
    mount = Mount(
        filesystem=r.choice("filesystem", FILESYSTEMS),
        locate=locate,
        label=label or None,
        subtype=subtype or None,
        format_on_fail=r.choice("format_on_fail", FORMAT_ON_FAIL),
        evidence=r.string("evidence"),
    )
    r.done()
    return mount


def _assessment(r: _Reader, *, guest: bool) -> Assessment:
    verdict = r.choice("verdict", VERDICTS, required=guest)
    assessment = Assessment(
        verdict=verdict or None,
        date=r.string("date", _DATE),
        summary=r.string("summary"),
        conditions=r.strings("conditions"),
        sources=r.strings("sources", non_empty=True),
    )
    r.done()
    return assessment


def _hardware(r: _Reader) -> HardwareRecord:
    record = HardwareRecord(
        date=r.string("date", _DATE),
        layout=r.string("layout"),
        result=r.choice("result", HW_RESULTS),
        scope=r.strings("scope", non_empty=True),
        not_validated=r.strings("not_validated"),
        open_issues=r.strings("open_issues"),
        evidence=r.string("evidence"),
    )
    r.done()
    return record


def _firmware(r: _Reader, roles: dict[str, str]) -> Firmware:
    ident = r.string("id", _ID)
    role = roles.get(ident, "guest")
    source_reader = r.sub("source")
    install_reader = r.sub("install", required=role != "launcher")
    assessment_reader = r.sub("assessment", required=role == "guest")
    firmware = Firmware(
        id=ident,
        name=r.string("name"),
        version=r.string("version", _VERSION),
        license=r.string("license"),
        chip=r.choice("chip", ("esp32s3",)),
        board=r.string("board"),
        format=r.choice("format", FORMATS),
        sd=r.boolean("sd"),
        source=_source(source_reader) if source_reader else _empty_source(),
        install=_install(install_reader) if install_reader else None,
        mounts=tuple(
            _mount(_Reader(m, f"{r.where}.mounts[{i}]", r.problems))
            # Required, so "mounts nothing" is always a deliberate `mounts = []`.
            for i, m in enumerate(r.tables("mounts", required=True))
        ),
        assessment=(
            _assessment(assessment_reader, guest=role == "guest") if assessment_reader else None
        ),
        hardware=tuple(
            _hardware(_Reader(h, f"{r.where}.hardware[{i}]", r.problems))
            for i, h in enumerate(r.tables("hardware"))
        ),
    )
    if role == "launcher" and firmware.sd:
        r.problems.append(f"{r.where}: Launcher is flashed over USB, so sd must be false")
    verdict = firmware.assessment.verdict if firmware.assessment else None
    if role == "guest" and firmware.sd and verdict not in ("safe", "conditional"):
        r.problems.append(
            f"{r.where}: sd = true needs a safe or conditional verdict, not {verdict}"
        )
    r.done()
    return firmware


def _empty_source() -> Source:
    return Source("", "", "", "", "", 0, "", "")


def _layout(r: _Reader) -> Layout:
    flash_size = r.integer("flash_size")
    partitions = []
    for index, entry in enumerate(r.tables("partitions", required=True)):
        p = _Reader(entry, f"{r.where}.partitions[{index}]", r.problems)
        label = p.string("label", _LABEL)
        type_name = p.choice("type", ("app", "data"))
        subtype_name = p.string("subtype")
        offset, size = p.integer("offset"), p.integer("size")
        p.done()
        type_ = type_code(type_name) if type_name else None
        subtype = subtype_code(type_, subtype_name) if type_ is not None else None
        if type_name and subtype is None:
            r.problems.append(f"{p.where}.subtype {subtype_name!r} is not a {type_name} subtype")
        if type_ is not None and subtype is not None:
            partitions.append(Partition(type_, subtype, offset, size, label, 0))
    layout = Layout(
        name=r.string("name"),
        description=r.string("description"),
        launcher=r.string("launcher", _ID),
        resident=r.string("resident", _ID),
        resident_data=r.string("resident_data", _LABEL),
        flash_size=flash_size,
        partitions=tuple(sorted(partitions, key=lambda p: p.offset)),
    )
    r.done()
    for problem in layout_problems(list(layout.partitions), flash_size or None):
        r.problems.append(f"{r.where}: {problem}")
    resident = [p for p in layout.partitions if p.label == layout.resident_data]
    if layout.resident_data and not (
        len(resident) == 1 and (resident[0].type, resident[0].subtype) == (0x01, 0x82)
    ):
        r.problems.append(
            f"{r.where}.resident_data must name exactly one data/spiffs partition in the layout"
        )
    return layout


def load(path: Path) -> Manifest:
    """Load and validate a manifest. Raises ManifestError listing every problem found."""
    try:
        document = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ManifestError(path, [f"cannot read it: {error.strerror}"]) from error
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise ManifestError(path, [f"not valid TOML: {error}"]) from error
    problems: list[str] = []
    root = _Reader(document, "manifest", problems)
    schema = root._get("schema", True)
    if schema is not None and schema != SCHEMA:
        problems.append(f"manifest.schema must be {SCHEMA}")
    layout_reader = root.sub("layout")
    layout = _layout(layout_reader) if layout_reader else None
    roles = {}
    if layout is not None:
        roles = {layout.launcher: "launcher", layout.resident: "resident"}
    entries = root.tables("firmware", required=True)
    firmware = tuple(
        _firmware(_Reader(entry, f"firmware[{i}]", problems), roles)
        for i, entry in enumerate(entries)
    )
    root.done()
    keys = [f.key for f in firmware]
    for key in sorted({k for k in keys if keys.count(k) > 1}):
        problems.append(f"{key} is listed more than once")
    digests = [f.source.sha256 for f in firmware if f.source.sha256]
    for digest in sorted({d for d in digests if digests.count(d) > 1}):
        problems.append(f"sha256 {digest[:12]}... is pinned by more than one entry")
    if layout is not None:
        for role, ident in (("launcher", layout.launcher), ("resident", layout.resident)):
            if ident and sum(1 for f in firmware if f.id == ident) != 1:
                problems.append(f"layout.{role} must name exactly one firmware entry")
        resident = next((f for f in firmware if f.id == layout.resident), None)
        if resident is not None and not any(
            m.locate == "first-of-subtype" or m.label == layout.resident_data
            for m in resident.mounts
        ):
            problems.append("the resident firmware declares no mount that reaches its data")
    if problems or layout is None:
        raise ManifestError(path, problems or ["layout is missing"])
    return Manifest(path, layout, firmware)
