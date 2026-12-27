"""Read and write OpenTag3D filament tags (NTAG215/216).

OpenTag3D is the open filament-tag standard: a plain NDEF record of MIME type
``application/opentag3d`` on an ordinary NTAG215 or NTAG216. No keys, no
signature, no proprietary hardware — any phone or a cheap PN532 can read and
write it. That is the whole reason it is useful here: a Bambu MIFARE tag is
signed and can never be rewritten, so it can never carry a running figure like
remaining grams. An OpenTag sticker can.

Two deliberate choices, both of which matter:

1. **The memory map is not hard-coded.** The standard tells implementers to
   parse its published ``spec.json`` rather than bake field addresses into
   code, so a spec bump becomes a file swap. This module does that, reading a
   copy vendored next to it.

2. **That copy is vendored, never fetched.** Reading it over the network at
   runtime would be the obvious implementation and it would be wrong here: the
   guard reaches the internet for its own releases alone. The file ships with the
   code; ``SPEC_VERSION`` records which revision.

Byte order is the trap. OpenTag3D integers are unsigned **big**-endian, the
opposite of the Bambu tags' little-endian, and the two formats are handled
side by side.
"""

from __future__ import annotations

import copy
import datetime
import json
import math
import struct
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

__all__ = [
    "OPENTAG_MIME",
    "GUARD_MIME",
    "Spec",
    "load_spec",
    "NdefRecord",
    "decode_tag",
    "build_tag",
    "OpenTagError",
    "UnsupportedVersionError",
]

OPENTAG_MIME = "application/opentag3d"

#: Our own record, carried alongside the standard one. The standard says a
#: reader loads the first application/opentag3d record and may ignore any
#: others, so extra records are legal and expected. Live figures such as
#: remaining grams belong here: OpenTag3D's measured_weight and
#: measured_length are manufacturing measurements, and writing a running
#: value into them would mislead every other reader.
#:
#: "bfg" is bambu-filament-guard. The name is terse on purpose: an NDEF
#: record pays for its type string on every tag, and the spelled-out name cost
#: 17 bytes more on a tag that has about ninety to spare.
GUARD_MIME = "application/x-bfg"

SPEC_FILE = Path(__file__).with_name("opentag3d_spec.json")

#: Writable user memory a tag must have to carry a compliant OpenTag3D record.
MIN_COMPLIANT_CAPACITY = 504

#: Usable user memory, in bytes, excluding manufacturer data, configuration
#: bytes, lock bytes and the capability container. Add to this with
#: register_tag_type; nothing here assumes a particular tag.
TAG_TYPES: dict[str, int] = {
    "NTAG215": 504,
    "NTAG216": 888,
}

#: What each type answers to GET_VERSION (60h), which is how a reader tells one
#: from another: NTAG213/215/216 data sheet, table 28.
TAG_VERSIONS: dict[str, bytes] = {
    "NTAG215": bytes.fromhex("0004040201001103"),
    "NTAG216": bytes.fromhex("0004040201001303"),
}

#: The first page of user memory. Below it are the tag's number, its lock bytes
#: and the capability container, which nothing here ever writes.
FIRST_PAGE = 4

#: The most universal tag, and OpenTag3D's own baseline: the standard sizes
#: its payload to fit an NTAG215 because it is the commonest tag around.
#: Larger tags are a drop-in; see register_tag_type.
DEFAULT_TAG_TYPE = "NTAG215"


def register_tag_type(
    name: str,
    capacity: int,
    *,
    version: bytes | None = None,
    allow_noncompliant: bool = False,
) -> None:
    """Teach this module another tag, so a bigger one needs no code change.

    ``version`` is the tag's eight-byte answer to GET_VERSION. A reader knows
    the tag by it, so a type registered without one can be built but not
    recognised on a reader. Refuses a tag too small for a compliant OpenTag3D
    record unless you say plainly that you want it anyway.
    """
    if capacity < MIN_COMPLIANT_CAPACITY and not allow_noncompliant:
        raise OpenTagError(
            f"{name} holds {capacity} bytes; OpenTag3D requires at least "
            f"{MIN_COMPLIANT_CAPACITY}. Pass allow_noncompliant=True to register it."
        )
    TAG_TYPES[name] = capacity
    if version is not None:
        TAG_VERSIONS[name] = bytes(version)


def capacity_of(tag_type: str) -> int:
    try:
        return TAG_TYPES[tag_type]
    except KeyError:
        raise OpenTagError(
            f"unknown tag type {tag_type!r}; known: {', '.join(sorted(TAG_TYPES))}. "
            "Use register_tag_type to add another."
        ) from None


class OpenTagError(ValueError):
    """A tag or payload could not be parsed."""


class UnsupportedVersionError(OpenTagError):
    """The tag declares a major version this code does not understand."""


# ---------------------------------------------------------------------------
# Specification
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SpecField:
    id: str
    name: str
    start: int
    length: int
    type: str
    scaling: float
    required: bool
    unit: str
    section: str
    description: str

    @property
    def end(self) -> int:
        return self.start + self.length


@dataclass(frozen=True)
class Spec:
    version: str
    mime_type: str
    fields: tuple[SpecField, ...]

    @property
    def major(self) -> int:
        return int(self.version.split(".")[0])

    @property
    def payload_length(self) -> int:
        """Bytes up to and including the highest field the spec defines."""
        return max(f.end for f in self.fields)

    def by_id(self, field_id: str) -> SpecField:
        for f in self.fields:
            if f.id == field_id:
                return f
        raise KeyError(
            f"unknown field {field_id!r}; known: " + ", ".join(f.id for f in self.fields)
        )

    @property
    def required_ids(self) -> tuple[str, ...]:
        return tuple(f.id for f in self.fields if f.required)


def load_spec(path: Path | str = SPEC_FILE) -> Spec:
    """Load the vendored OpenTag3D specification. Never touches the network."""
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    fields: list[SpecField] = []
    for section in ("core", "extended"):
        for raw in doc[section]["fields"]:
            fields.append(
                SpecField(
                    id=raw["id"],
                    name=raw["name"],
                    start=int(raw["start"], 16),
                    length=int(raw["length"]),
                    type=raw["type"],
                    scaling=float(raw.get("scaling", 1)),
                    required=bool(raw.get("required", False)),
                    unit=raw.get("unit", ""),
                    section=section,
                    description=raw.get("description", ""),
                )
            )
    fields.sort(key=lambda f: f.start)
    return Spec(doc["version"], doc["mime_type"], tuple(fields))


SPEC = load_spec()
SPEC_VERSION = SPEC.version


# ---------------------------------------------------------------------------
# Field codecs
# ---------------------------------------------------------------------------


def _decode_field(field: SpecField, raw: bytes) -> Any:
    if field.type in ("utf8", "ascii"):
        encoding = "utf-8" if field.type == "utf8" else "ascii"
        return raw.split(b"\x00")[0].decode(encoding, errors="replace").strip()
    if field.type == "rgba":
        return raw.hex().upper()
    if field.type == "date":
        year, month, day = struct.unpack(">HBB", raw)
        if not year:
            return None
        return f"{year:04d}-{month:02d}-{day:02d}"
    if field.type == "time":
        hour, minute, second = raw
        return f"{hour:02d}:{minute:02d}:{second:02d}"
    if field.type == "int":
        value = int.from_bytes(raw, "big", signed=False)
        if field.scaling == 1:
            return value
        scaled = value * field.scaling
        # Whole-number scaling (temperatures are stored as Celsius / 5) still
        # describes an integer quantity, so do not hand back 250.0 for 250.
        if field.scaling == int(field.scaling):
            return int(round(scaled))
        # 0.001 scaling means three implied decimals; keep it exact-looking.
        return round(scaled, 3)
    raise OpenTagError(f"field {field.id!r} has unsupported type {field.type!r}")


def _encode_field(field: SpecField, value: Any) -> bytes:
    if field.type in ("utf8", "ascii"):
        encoding = "utf-8" if field.type == "utf8" else "ascii"
        raw = str(value).encode(encoding)
        if len(raw) > field.length:
            raw = _truncate(raw, field.length, encoding)
        return raw.ljust(field.length, b"\x00")
    if field.type == "rgba":
        text = str(value).lstrip("#").upper()
        if len(text) == 6:
            text += "FF"
        if len(text) != 8:
            raise OpenTagError(f"{field.id}: colour must be RRGGBB or RRGGBBAA")
        return bytes.fromhex(text)
    if field.type == "date":
        year, month, day = _split_ints(value, 3, field.id, "YYYY-MM-DD")
        return struct.pack(">HBB", year, month, day)
    if field.type == "time":
        hour, minute, second = _split_ints(value, 3, field.id, "HH:MM:SS")
        return bytes((hour, minute, second))
    if field.type == "int":
        stored = round(float(value) / field.scaling)
        limit = (1 << (8 * field.length)) - 1
        if not 0 <= stored <= limit:
            raise OpenTagError(
                f"{field.id}: {value} encodes to {stored}, outside 0..{limit} "
                f"for a {field.length}-byte field"
            )
        return stored.to_bytes(field.length, "big")
    raise OpenTagError(f"field {field.id!r} has unsupported type {field.type!r}")


def _truncate(raw: bytes, limit: int, encoding: str) -> bytes:
    """Cut to `limit` bytes without splitting a multi-byte character."""
    cut = raw[:limit]
    while cut:
        try:
            cut.decode(encoding)
            return cut
        except UnicodeDecodeError:
            cut = cut[:-1]
    return b""


def _split_ints(value: Any, count: int, field_id: str, shape: str) -> list[int]:
    if isinstance(value, (list, tuple)):
        parts = [int(v) for v in value]
    else:
        text = str(value).replace("/", "-").replace(":", "-").replace(",", "-")
        try:
            parts = [int(p) for p in text.split("-")]
        except ValueError:
            raise OpenTagError(f"{field_id}: expected {shape}, got {value!r}") from None
    if len(parts) != count:
        raise OpenTagError(f"{field_id}: expected {shape}, got {value!r}")
    return parts


# ---------------------------------------------------------------------------
# Payload
# ---------------------------------------------------------------------------


def decode_payload(payload: bytes, spec: Spec = SPEC) -> dict[str, Any]:
    """Decode an OpenTag3D payload into field ids.

    A short payload is legal: the standard says any byte the payload does not
    reach is read as 0x00.
    """
    padded = payload.ljust(spec.payload_length, b"\x00")
    out: dict[str, Any] = {}
    for field in spec.fields:
        out[field.id] = _decode_field(field, padded[field.start : field.end])
    return out


def encode_payload(
    values: dict[str, Any],
    spec: Spec = SPEC,
    *,
    require: bool = True,
) -> bytes:
    """Build an OpenTag3D payload. Unset bytes stay 0x00, as the spec says."""
    values = dict(values)
    values.setdefault("tag_version", float(spec.version))
    if require:
        missing = [fid for fid in spec.required_ids if values.get(fid) in (None, "")]
        if missing:
            raise OpenTagError(
                "these fields are required by the spec: " + ", ".join(missing)
            )
    buffer = bytearray(spec.payload_length)
    for field_id, value in values.items():
        if value is None:
            continue
        field = spec.by_id(field_id)
        buffer[field.start : field.end] = _encode_field(field, value)
    return bytes(buffer)


def check_version(payload_version: float, spec: Spec = SPEC) -> str | None:
    """Apply the spec's own compatibility rule. Returns a warning, or None.

    Newer minor version: warn and carry on. Newer major: refuse.
    """
    tag_major = int(payload_version)
    if tag_major > spec.major:
        raise UnsupportedVersionError(
            f"tag declares OpenTag3D v{payload_version:.3f}, but this build "
            f"understands v{spec.version}. Refusing to parse a newer major version."
        )
    if payload_version > float(spec.version):
        return (
            f"tag declares OpenTag3D v{payload_version:.3f}, newer than the "
            f"bundled spec v{spec.version}; unknown fields were ignored"
        )
    return None


# ---------------------------------------------------------------------------
# NDEF
# ---------------------------------------------------------------------------

TNF_MEDIA = 0x02
TNF_WELL_KNOWN = 0x01


@dataclass
class NdefRecord:
    tnf: int
    type: bytes
    payload: bytes
    id: bytes = b""

    @property
    def mime(self) -> str:
        return self.type.decode("ascii", errors="replace")

    def encode(self, *, first: bool, last: bool) -> bytes:
        short = len(self.payload) < 256
        header = self.tnf & 0x07
        if first:
            header |= 0x80  # MB
        if last:
            header |= 0x40  # ME
        if short:
            header |= 0x10  # SR
        if self.id:
            header |= 0x08  # IL
        out = bytearray([header, len(self.type)])
        if short:
            out.append(len(self.payload))
        else:
            out += struct.pack(">I", len(self.payload))
        if self.id:
            out.append(len(self.id))
        out += self.type
        out += self.id
        out += self.payload
        return bytes(out)


def build_ndef_message(records: Iterable[NdefRecord]) -> bytes:
    records = list(records)
    if not records:
        raise OpenTagError("an NDEF message needs at least one record")
    return b"".join(
        r.encode(first=(i == 0), last=(i == len(records) - 1))
        for i, r in enumerate(records)
    )


def parse_ndef_message(data: bytes) -> list[NdefRecord]:
    """The records of an NDEF message. A tag is written by strangers and read
    over the air, so a message that ends in the middle of a record is an error
    that says so, whatever byte it ends on."""
    try:
        return _records(data)
    except (IndexError, struct.error):
        raise OpenTagError("the NDEF message ends in the middle of a record") from None


def _records(data: bytes) -> list[NdefRecord]:
    records: list[NdefRecord] = []
    pos = 0
    while pos < len(data):
        header = data[pos]
        if header == 0xFE or header == 0x00:
            break
        if header & 0x20:  # CF: a payload in chunks, which a rewrite here would lose the end of
            raise OpenTagError("the NDEF message is in chunks, which this does not read")
        pos += 1
        if pos >= len(data):
            raise OpenTagError("NDEF record truncated at the type length")
        type_len = data[pos]
        pos += 1
        short = bool(header & 0x10)
        if short:
            payload_len = data[pos]
            pos += 1
        else:
            payload_len = struct.unpack_from(">I", data, pos)[0]
            pos += 4
        if header & 0x08:  # IL: an ID length byte follows
            id_len = data[pos]
            pos += 1
        else:
            id_len = 0
        rtype = bytes(data[pos : pos + type_len])
        pos += type_len
        rid = bytes(data[pos : pos + id_len])
        pos += id_len
        payload = bytes(data[pos : pos + payload_len])
        if len(payload) != payload_len:
            raise OpenTagError(
                f"NDEF record claims {payload_len} payload bytes, {len(payload)} present"
            )
        pos += payload_len
        records.append(NdefRecord(header & 0x07, rtype, payload, rid))
        if header & 0x40:  # ME
            break
    if not records:
        raise OpenTagError("no NDEF records found")
    return records


def wrap_tlv(message: bytes) -> bytes:
    """Wrap an NDEF message in a Type-2 NDEF TLV, with a terminator."""
    if len(message) < 0xFF:
        head = bytes([0x03, len(message)])
    else:
        head = b"\x03\xff" + struct.pack(">H", len(message))
    return head + message + b"\xfe"


def find_ndef(data: bytes) -> tuple[int, int, int] | None:
    """Where the NDEF TLV is in a Type-2 tag's TLV area: (its first byte, the
    first byte of its message, the message's length), or None without one."""
    pos = 0
    while pos < len(data):
        tag = data[pos]
        if tag == 0xFE:
            break
        if tag == 0x00:  # NULL TLV, no length
            pos += 1
            continue
        if pos + 1 >= len(data):
            break
        start, length = pos, data[pos + 1]
        pos += 2
        if length == 0xFF:
            if pos + 2 > len(data):
                break
            length = struct.unpack_from(">H", data, pos)[0]
            pos += 2
        if tag == 0x03:
            return start, pos, length
        pos += length
    return None


def unwrap_tlv(data: bytes) -> bytes:
    """Pull the NDEF message out of a Type-2 tag's TLV area."""
    found = find_ndef(data)
    if found is None:
        raise OpenTagError("no NDEF TLV (0x03) found on this tag")
    _, start, length = found
    return bytes(data[start : start + length])


def place(area: bytes, image: bytes) -> bytes:
    """The TLV area with ``image`` (wrap_tlv) where its NDEF TLV is.

    What stands before that TLV stays: some tags leave the factory with a
    Lock Control TLV there. So do the bytes behind the new message, which no
    reader looks at past the terminator, and which would cost writes.
    """
    found = find_ndef(area)
    start = found[0] if found else 0
    if start + len(image) > len(area):
        raise OpenTagError(
            f"what is to be written is {start + len(image)} bytes, over the {len(area)} "
            f"this tag has for it"
        )
    return area[:start] + image + area[start + len(image) :]


def cut_short(area: bytes) -> bool:
    """Whether a write to this tag was cut short.

    A write here first sets the message's length to 0 and sets the real length
    last (guard_reader.steps), so a tag taken away in between reads as an
    empty message with a spool's data still behind it. A tag that never held
    a spool has no such data.
    """
    found = find_ndef(area)
    return bool(found) and found[2] == 0 and OPENTAG_MIME.encode("ascii") in area


# ---------------------------------------------------------------------------
# The guard's own record
# ---------------------------------------------------------------------------

#: Schema version of the guard record. Bump it when a field changes meaning.
GUARD_SCHEMA = 1

#: Long name -> the short key actually stored, because tag space is finite.
#: Short keys cost about a third of what readable ones would, and the long
#: names are what the rest of the code and the UI use.
GUARD_KEYS: dict[str, str] = {
    "schema": "v",
    # Remaining amount: the headline. A Bambu tag can never hold this.
    "remaining_g": "rg",
    "remaining_at": "rt",
    # Spool-bound delivery history. The guard learns accuracy per tray, but
    # how much a spool actually yielded against what it claimed belongs to the
    # spool, and travels with it between trays and between printers.
    "delivered_g": "dg",
    "claimed_g": "cg",
    "prints": "np",
    # Moisture history.
    "dry_cycles": "dc",
    "dried_on": "dd",
    # Cost, so cost-per-print falls out.
    "purchased_on": "pd",
    "cost": "pc",
    "currency": "cu",
    # Age, which matters for PA and TPU.
    "opened_on": "od",
}


def _number(low: float, high: float):
    return lambda v: type(v) in (int, float) and math.isfinite(v) and low <= v <= high


def _day(value: Any) -> bool:
    try:
        return isinstance(value, str) and bool(datetime.date.fromisoformat(value))
    except ValueError:
        return False


#: What each field may hold. Anyone can write to these tags, so a value read
#: off one is checked before it reaches the ledger or the card.
GUARD_SOUND = {
    "remaining_g": _number(0, 20000),
    "remaining_at": lambda v: when(v) is not None,
    "delivered_g": _number(0, 1e6),
    "claimed_g": _number(0, 1e6),
    "prints": lambda v: type(v) is int and 0 <= v <= 1e6,
    "dry_cycles": lambda v: type(v) is int and 0 <= v <= 1e6,
    "dried_on": _day,
    "purchased_on": _day,
    "cost": _number(0, 1e6),
    "currency": lambda v: isinstance(v, str) and len(v) <= 8 and v.isprintable(),
    "opened_on": _day,
}

#: How remaining_at is written: UTC, to the second.
STAMP = "%Y-%m-%dT%H:%M:%SZ"


def stamp(at: float | None = None) -> str:
    return time.strftime(STAMP, time.gmtime(at))


def when(text: Any) -> float | None:
    """The time a remaining_at names, in seconds, or None when it names none."""
    try:
        at = datetime.datetime.fromisoformat(text)
        return (at if at.tzinfo else at.replace(tzinfo=datetime.timezone.utc)).timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        return None


_GUARD_KEYS_INVERSE = {short: long for long, short in GUARD_KEYS.items()}


@dataclass
class GuardRecord:
    """Spool-bound data the guard keeps on the tag itself.

    Every field is optional: a spool you have only just weighed has a
    remaining amount and nothing else. What a newer version wrote is preserved
    on read so that a read-modify-write here never destroys it: its schema,
    the keys unknown here (``unknown``), and a known key with a value this
    version cannot use (``unsound``, by its short name), which gives way only
    to a value set here.
    """

    remaining_g: float | None = None
    remaining_at: str | None = None
    delivered_g: float | None = None
    claimed_g: float | None = None
    prints: int | None = None
    dry_cycles: int | None = None
    dried_on: str | None = None
    purchased_on: str | None = None
    cost: float | None = None
    currency: str | None = None
    opened_on: str | None = None
    unknown: dict[str, Any] = None  # type: ignore[assignment]
    unsound: dict[str, Any] = None  # type: ignore[assignment]
    schema: Any = GUARD_SCHEMA

    def __post_init__(self) -> None:
        self.unknown = self.unknown or {}
        self.unsound = self.unsound or {}

    # -- derived figures ----------------------------------------------------

    @property
    def accuracy(self) -> float | None:
        """Delivered over claimed: below 1.0 means the spool ran short.

        This is the number the 2026-11-19 spool would have carried: it
        reported 105 g and gave up 84-85 g, an accuracy of about 0.81.
        """
        if not self.claimed_g or self.delivered_g is None:
            return None
        return round(self.delivered_g / self.claimed_g, 4)

    @property
    def cost_per_gram(self) -> float | None:
        if self.cost is None or not self.claimed_g:
            return None
        return round(self.cost / self.claimed_g, 6)

    def cost_of(self, grams: float) -> float | None:
        """What `grams` of this filament cost."""
        per_gram = self.cost_per_gram
        return None if per_gram is None else round(per_gram * grams, 2)

    # -- serialisation ------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        # A schema that is no whole number is none this build can compare: as read.
        schema = max(self.schema, GUARD_SCHEMA) if type(self.schema) is int else self.schema
        out: dict[str, Any] = {GUARD_KEYS["schema"]: schema, **self.unsound}
        for long, short in GUARD_KEYS.items():
            if long == "schema":
                continue
            value = getattr(self, long)
            if value is not None:
                out[short] = value
        out.update(self.unknown)
        return out

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "GuardRecord":
        known = {}
        unknown = {}
        for short, value in raw.items():
            long = _GUARD_KEYS_INVERSE.get(short)
            if long is None:
                unknown[short] = value
            else:
                known[long] = value
        return cls(**known, unknown=unknown)

    def encoded_size(self) -> int:
        """Bytes this record's payload will take on the tag."""
        return len(_guard_payload(self))

    def is_empty(self) -> bool:
        return not any(
            getattr(self, long) is not None
            for long in GUARD_KEYS
            if long != "schema"
        ) and not self.unknown


def _guard_payload(record: "GuardRecord | dict[str, Any]") -> bytes:
    data = record.to_dict() if isinstance(record, GuardRecord) else dict(record)
    return json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8")


# ---------------------------------------------------------------------------
# Whole-tag read and write
# ---------------------------------------------------------------------------


@dataclass
class TagContents:
    """What a scan of an OpenTag3D tag yielded."""

    fields: dict[str, Any]
    guard: "GuardRecord"
    records: list[NdefRecord]
    warnings: list[str]

    def cost_of(self, grams: float) -> float | None:
        """What ``grams`` of this spool cost: its price over the weight the
        standard record gives a full one. The guard record's claimed_g is what
        the spool was said to hold when it was tagged, which for a spool
        tagged half used is not what the price was paid for; it stands in only
        where the tag names no full weight."""
        full = self.fields.get("weight") or self.guard.claimed_g
        if self.guard.cost is None or not full:
            return None
        return round(self.guard.cost / full * grams, 2)

    @property
    def spare_records(self) -> list[NdefRecord]:
        return [r for r in self.records if r.mime not in (OPENTAG_MIME, GUARD_MIME)]


def decode_tag(data: bytes, spec: Spec = SPEC) -> TagContents:
    """Decode the user memory of an OpenTag3D tag.

    ``data`` is the tag's user memory, starting at the NDEF TLV, or the NDEF
    message itself.
    """
    try:
        message = unwrap_tlv(data)
    except OpenTagError:
        message = data
    records = parse_ndef_message(message)

    primary = next(
        (r for r in records if r.tnf == TNF_MEDIA and r.mime == OPENTAG_MIME), None
    )
    if primary is None:
        raise OpenTagError(
            f"no {OPENTAG_MIME} record on this tag, so it is not an OpenTag3D tag"
        )

    warnings: list[str] = []
    fields = decode_payload(primary.payload, spec)
    warning = check_version(float(fields.get("tag_version") or 0), spec)
    if warning:
        warnings.append(warning)
    if len(primary.payload) < spec.payload_length:
        warnings.append(
            f"payload is {len(primary.payload)} bytes, spec defines "
            f"{spec.payload_length}; the remainder was read as 0x00"
        )

    guard = GuardRecord()
    guard_record = next((r for r in records if r.mime == GUARD_MIME), None)
    if guard_record is not None:
        try:
            raw = json.loads(guard_record.payload.decode("utf-8"))
            if not isinstance(raw, dict):
                raise OpenTagError("guard record is not a JSON object")
            guard = GuardRecord.from_dict(raw)
            for long, sound in GUARD_SOUND.items():
                value = getattr(guard, long)
                if value is not None and not sound(value):
                    setattr(guard, long, None)
                    guard.unsound[GUARD_KEYS[long]] = value
                    warnings.append(f"the tag's {long} is no value it can have, and was left out")
            stored_schema = raw.get(GUARD_KEYS["schema"])
            if isinstance(stored_schema, int) and stored_schema > GUARD_SCHEMA:
                warnings.append(
                    f"guard record is schema v{stored_schema}, newer than this "
                    f"build's v{GUARD_SCHEMA}; its extra fields were kept but not read"
                )
        except (UnicodeDecodeError, ValueError, RecursionError) as exc:
            warnings.append(f"guard record is present but unreadable: {exc}")

    return TagContents(fields=fields, guard=guard, records=records, warnings=warnings)


def build_tag(
    fields: dict[str, Any],
    guard: "GuardRecord | dict[str, Any] | None" = None,
    extra: Iterable[NdefRecord] = (),
    *,
    spec: Spec = SPEC,
    tag_type: str = DEFAULT_TAG_TYPE,
    require: bool = True,
) -> bytes:
    """Build the user-memory image for an OpenTag3D tag.

    The standard record comes first, so any reader finds it immediately. The
    guard's own record follows, then anything in ``extra``.
    """
    records = [
        NdefRecord(TNF_MEDIA, OPENTAG_MIME.encode("ascii"),
                   encode_payload(fields, spec, require=require))
    ]
    if guard is not None and not (
        isinstance(guard, GuardRecord) and guard.is_empty()
    ):
        records.append(
            NdefRecord(TNF_MEDIA, GUARD_MIME.encode("ascii"), _guard_payload(guard))
        )
    records.extend(extra)
    return image_of(records, tag_type)


def image_of(records: Iterable[NdefRecord], tag_type: str = DEFAULT_TAG_TYPE) -> bytes:
    """The records as a tag's user memory holds them, or an error that names a
    tag that would hold them."""
    image = wrap_tlv(build_ndef_message(records))
    capacity = capacity_of(tag_type)
    if len(image) > capacity:
        roomier = sorted(
            (c, n) for n, c in TAG_TYPES.items() if c >= len(image)
        )
        suggestion = (
            f" {roomier[0][1]} would hold it."
            if roomier
            else " Store less in the guard record."
        )
        raise OpenTagError(
            f"image is {len(image)} bytes, over the {capacity} bytes a "
            f"{tag_type} holds.{suggestion}"
        )
    return image


def rewrite(
    contents: TagContents,
    guard: "GuardRecord",
    *,
    fields: dict[str, Any] | None = None,
    spec: Spec = SPEC,
    tag_type: str = DEFAULT_TAG_TYPE,
) -> bytes:
    """The image of a tag that was read, with its guard record in place of the
    old one and nothing else changed.

    The standard record is not decoded and built again: a newer revision may
    have put a field where this one knows none, and it would be lost. Only the
    bytes of the ``fields`` named are written into it. Other records stay as
    they are, where they are.
    """
    ours = NdefRecord(TNF_MEDIA, GUARD_MIME.encode("ascii"), _guard_payload(guard))
    records: list[NdefRecord] = []
    placed = False
    for record in contents.records:
        if record.mime == GUARD_MIME:
            if not placed:
                records.append(ours)
                placed = True
            continue
        if fields and record.mime == OPENTAG_MIME and not any(r.mime == OPENTAG_MIME for r in records):
            payload = bytearray(record.payload)
            for field_id, value in fields.items():
                field = spec.by_id(field_id)
                payload.extend(bytes(max(0, field.end - len(payload))))
                payload[field.start : field.end] = _encode_field(field, value)
            record = NdefRecord(record.tnf, record.type, bytes(payload), record.id)
        records.append(record)
    if not placed:
        first = next(i for i, r in enumerate(records) if r.mime == OPENTAG_MIME)
        records.insert(first + 1, ours)
    return image_of(records, tag_type)


def spare_capacity(image: bytes, tag_type: str = DEFAULT_TAG_TYPE) -> int:
    """Bytes still free on the tag after this image."""
    return capacity_of(tag_type) - len(image)


# ---------------------------------------------------------------------------
# Into the guard
# ---------------------------------------------------------------------------
#
# A tag reading is an amount the printer does not measure, which is what a
# typed amount already is, so it goes in through the same door: one entry per
# spool, counted down by the prints since. Nothing in the check, the reserve,
# the running-print subtraction or the learning changes.


def tray_identity(contents: TagContents) -> list[str]:
    """The tag's filament as the ledger names one: ['PETG', 'Translucent Purple'].

    The guard matches a spool by material and colour, so a tag has to be read
    the same way. OpenTag3D keeps the base material and its modifier apart
    ("PETG" plus "CF"), while the guard's type is one word, so only the base
    material is compared.
    """
    return [
        str(contents.fields.get("material") or "").upper(),
        str(contents.fields.get("color_name") or ""),
    ]


def split_type(kind: str) -> tuple[str, str]:
    """A tray's type as OpenTag3D names one: 'PETG-CF' is PETG, modified by CF."""
    base, _, mod = str(kind or "").upper().partition("-")
    return base[: SPEC.by_id("material").length], mod[: SPEC.by_id("material_mod").length]


def mismatch(contents: TagContents, tray: dict) -> str | None:
    """Why this tag does not belong to this tray, or None when it does.

    Worth doing before anything is entered: a spool's tag carries its own
    material, and entering a PETG tag's amount against a tray of PLA would
    quietly hand the check a figure for the wrong filament. A modifier the
    tray names (the CF of PETG-CF) has to be on the tag; one that only the tag
    names (Silk, HF, Pro) is more than the printer reports.
    """
    material = str(contents.fields.get("material") or "").upper()
    held = str(tray.get("type") or "").upper()
    if not material:
        return "the tag names no material"
    base, mod = split_type(held)
    named = str(contents.fields.get("material_mod") or "").upper()
    if material == held or (material == base and (not mod or named == mod)):
        return None
    said = f"{material}-{named}" if mod and named else material
    return f"the tag is {said}, the tray holds {held or '?'}"


def remaining_of(contents: TagContents) -> float | None:
    """The grams the tag says are left, or None when it has never been written."""
    return contents.guard.remaining_g


def left_on(contents: TagContents, note: dict | None = None) -> float | None:
    """The grams on the spool now: what its tag says, less the prints the guard
    has counted since that are not on it yet (note: guard_ledger.tag_note)."""
    grams = remaining_of(contents)
    if grams is None:
        return None
    return round(max(0.0, grams - sum(p["g"] for p in (note or {}).get("used", []))), 1)


def enter_reading(
    serial: str,
    tray: dict,
    contents: TagContents,
    *,
    uid: str | None = None,
    message: str | None = None,
    force: bool = False,
) -> float:
    """Enter a tag's remaining amount for a tray, as an entered amount.

    ``uid`` is the tag's number: with it, the prints counted since the tag was
    written come off its amount first, and those that follow are kept for it
    (guard_ledger); ``message`` names the message ``contents`` is, where more
    than one is known of the tag (guard_ledger.spool_tag). Refuses a tag whose filament is not the tray's, a tray the
    printer measures, and a spool that a print of unknown grams has drawn on,
    unless ``force`` says the owner meant it. Returns the grams entered.
    """
    import guard_ledger  # here, not at import time: guard_ledger pulls in the guard itself

    def left(state: dict) -> float:
        # In the step that writes the entry (guard_ledger.enter): what is known of
        # the tag may change until then.
        note = guard_ledger.tag_note(uid, message, state)
        grams = left_on(contents, note)
        if grams is None:
            raise OpenTagError(
                "this tag carries no remaining amount yet; weigh the spool and write it first"
            )
        if not force:
            why = mismatch(contents, tray)
            if why is not None:
                raise OpenTagError(f"this tag is not for this tray: {why}")
            if tray.get("grams") is not None and not tray.get("entered"):
                raise OpenTagError(
                    f"the printer measures {tray['label']} itself: the guard counts its reading, not the tag"
                )
            if note.get("doubt"):
                raise OpenTagError(
                    f"the spool may hold less than its tag says, and how much less is not known ({note['doubt']}): "
                    "weigh it, enter the amount and write it to the tag"
                )
        return grams

    return guard_ledger.enter(
        serial, tray, left, source="tag", tag=uid, written=when(contents.guard.remaining_at), message=message
    )


def after_print(
    contents: TagContents, used_g: float, claimed_g: float | None = None
) -> GuardRecord:
    """The guard record to write back once a print has finished.

    Takes the used grams off what was left, and adds to what the spool has
    delivered against what it claimed, which is the spool's own accuracy. The
    caller writes the result to the tag; nothing here touches hardware.
    """
    record = contents.guard
    if record.remaining_g is not None:
        record.remaining_g = round(max(0.0, record.remaining_g - used_g), 1)
    record.delivered_g = round((record.delivered_g or 0.0) + used_g, 1)
    if claimed_g is not None:
        record.claimed_g = round((record.claimed_g or 0.0) + claimed_g, 1)
    record.prints = (record.prints or 0) + 1
    return record


def with_prints(contents: TagContents, used: Iterable[dict]) -> GuardRecord:
    """The guard record with the prints kept for the spool (guard_ledger) in it.
    ``contents`` stays as it was read: the write may yet fail.

    The amount is then as it was after the last of them, not as of now: dated
    now, it passed for one weighed during a print that has not come off it, of
    which only the rest was then taken off (guard_ledger.since_written).
    """
    held, used = copy.deepcopy(contents), list(used)
    for p in used:
        after_print(held, p["g"])
    if used and held.guard.remaining_g is not None:
        held.guard.remaining_at = stamp(max(when(held.guard.remaining_at) or 0, used[-1]["at"]))
    return held.guard


#: Print temperature, bed temperature and density for a tag made from a tray,
#: where the sliced plate does not say: the standard asks for all three. The
#: densities of PLA, PETG and ABS are the ones it recommends; the rest are
#: common figures, to be corrected with any OpenTag3D app.
TYPICAL = {
    "PLA": (220, 60, 1.24),
    "PETG": (250, 80, 1.27),
    "ABS": (260, 100, 1.07),
    "ASA": (260, 100, 1.07),
    "TPU": (230, 45, 1.21),
    "PA": (280, 100, 1.14),
    "PC": (270, 110, 1.20),
    "PVA": (220, 60, 1.23),
}

#: The full weight written where the printer reports none, in grams.
FULL_SPOOL_G = 1000


def fields_of(tray: dict, filament: dict | None = None) -> dict[str, Any]:
    """The standard fields of a new tag for the spool in a tray (as
    filament_guard.trays_of gives it), with what the sliced plate says of the
    filament printed from it (filament_guard.parse_plate) where there is one."""
    base, mod = split_type(tray["type"])
    heat, bed, density = TYPICAL.get(base, (0, 0, 0))
    filament = filament or {}
    # An entered amount's 'weight' is the grams first typed, not a full spool's.
    full = tray.get("weight") if not tray.get("entered") else None
    return {
        "material": base,
        "material_mod": mod,
        "manufacturer": "Bambu Lab" if tray.get("spool") else "Unknown",
        "color_1": tray["colour"],
        "diameter": 1.75,
        "weight": round(full or FULL_SPOOL_G),
        "print_temp": filament.get("temp") or heat,
        "bed_temp": bed,
        "density": filament.get("density") or density,
    }


def new_tag(
    tray: dict,
    guard: "GuardRecord",
    filament: dict | None = None,
    *,
    tag_type: str = DEFAULT_TAG_TYPE,
) -> bytes:
    """The image of a new tag for the spool in a tray. A material TYPICAL does
    not list has its temperatures and density left at 0, "not given"."""
    return build_tag(fields_of(tray, filament), guard, tag_type=tag_type, require=False)
