"""Tests for the OpenTag3D codec and the guard's own tag record."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

import guard_tag as ot

# A spec-compliant tag: every required field populated.
VALID_FIELDS = {
    "material": "PETG",
    "material_mod": "CF",
    "manufacturer": "Polar Filament",
    "color_name": "Translucent Purple",
    "color_1": "8A2BE2FF",
    "diameter": 1.75,
    "weight": 1000,
    "print_temp": 250,
    "bed_temp": 80,
    "density": 1.27,
}


def build(**over):
    fields = dict(VALID_FIELDS)
    fields.update(over)
    return fields


# ---------------------------------------------------------------------------
# The vendored spec
# ---------------------------------------------------------------------------


def test_spec_is_vendored_beside_the_code():
    assert ot.SPEC_FILE.exists(), "the spec must ship with the code, never be fetched"
    assert ot.SPEC_FILE.parent == ot.Path(ot.__file__).parent


def test_the_built_guard_ships_the_spec():
    # build.py copies a fixed tuple of files into the zip beside the code. A merge that takes the other side of that
    # line drops the spec without a word: the built guard then reads no spool tag, and every other test still passes,
    # as they run from the source folder. The tuple itself is read, not the file's text, where a comment naming the
    # spec would keep a text search green.
    tree = ast.parse((Path(__file__).resolve().parents[1] / "build.py").read_text(encoding="utf-8"))
    tuples = [{e.value for e in n.elts if isinstance(e, ast.Constant)} for n in ast.walk(tree) if isinstance(n, ast.Tuple)]
    copied = [names for names in tuples if "README.md" in names]          # the files copied beside the code
    assert len(copied) == 1 and ot.SPEC_FILE.name in copied[0], copied


def test_spec_loads_and_declares_its_version():
    assert ot.SPEC.mime_type == ot.OPENTAG_MIME
    assert ot.SPEC.major == 1
    assert ot.SPEC_VERSION == ot.SPEC.version


def test_spec_fields_do_not_overlap():
    occupied: set[int] = set()
    for f in ot.SPEC.fields:
        span = set(range(f.start, f.end))
        assert not (span & occupied), f"{f.id} overlaps an earlier field"
        occupied |= span


def test_spec_payload_is_187_bytes():
    assert ot.SPEC.payload_length == 187


def test_every_required_field_is_known():
    for fid in ot.SPEC.required_ids:
        assert ot.SPEC.by_id(fid).required


def test_unknown_field_is_reported_with_the_known_ones():
    with pytest.raises(KeyError, match="unknown field"):
        ot.SPEC.by_id("no_such_field")


# ---------------------------------------------------------------------------
# Field encoding
# ---------------------------------------------------------------------------


def test_integers_are_big_endian_not_little():
    # weight is a 2-byte int at 0x5E with no scaling. 1000 == 0x03E8.
    payload = ot.encode_payload(build(weight=1000))
    start = ot.SPEC.by_id("weight").start
    assert payload[start : start + 2] == b"\x03\xe8", "must be big-endian"


def test_temperatures_are_stored_divided_by_five():
    payload = ot.encode_payload(build(print_temp=250))
    start = ot.SPEC.by_id("print_temp").start
    assert payload[start] == 50
    assert ot.decode_payload(payload)["print_temp"] == 250


def test_integer_scaled_fields_decode_as_integers():
    decoded = ot.decode_payload(ot.encode_payload(build(print_temp=250, bed_temp=80)))
    assert decoded["print_temp"] == 250 and isinstance(decoded["print_temp"], int)
    assert decoded["bed_temp"] == 80 and isinstance(decoded["bed_temp"], int)


def test_millimetre_fields_keep_three_decimals():
    decoded = ot.decode_payload(ot.encode_payload(build(diameter=1.75, density=1.27)))
    assert decoded["diameter"] == 1.75
    assert decoded["density"] == 1.27


def test_tag_version_defaults_to_the_bundled_spec():
    decoded = ot.decode_payload(ot.encode_payload(build()))
    assert decoded["tag_version"] == float(ot.SPEC_VERSION)


@pytest.mark.parametrize(
    "field,value,expected",
    [
        ("color_1", "#FF8800", "FF8800FF"),
        ("color_1", "FF8800AA", "FF8800AA"),
        ("color_2", "00FF00FF", "00FF00FF"),
    ],
)
def test_colours_round_trip(field, value, expected):
    decoded = ot.decode_payload(ot.encode_payload(build(**{field: value})))
    assert decoded[field] == expected


def test_bad_colour_is_rejected():
    with pytest.raises(ot.OpenTagError, match="RRGGBB"):
        ot.encode_payload(build(color_1="12345"))


def test_date_and_time_round_trip():
    decoded = ot.decode_payload(
        ot.encode_payload(build(mfg_date="2026-11-02", mfg_time="14:30:05"))
    )
    assert decoded["mfg_date"] == "2026-11-02"
    assert decoded["mfg_time"] == "14:30:05"


def test_absent_date_decodes_as_none():
    assert ot.decode_payload(ot.encode_payload(build()))["mfg_date"] is None


def test_malformed_date_is_rejected():
    with pytest.raises(ot.OpenTagError, match="YYYY-MM-DD"):
        ot.encode_payload(build(mfg_date="November 2nd"))


def test_value_too_large_for_its_field_is_rejected():
    with pytest.raises(ot.OpenTagError, match="outside 0"):
        ot.encode_payload(build(weight=70000))  # 2-byte field


def test_overlong_string_is_truncated_without_splitting_a_character():
    fields = build(manufacturer="Ü" * 20)  # 2 bytes each, 16-byte field
    decoded = ot.decode_payload(ot.encode_payload(fields))
    assert decoded["manufacturer"] == "Ü" * 8


def test_required_fields_are_enforced():
    incomplete = dict(VALID_FIELDS)
    del incomplete["density"]
    with pytest.raises(ot.OpenTagError, match="density"):
        ot.encode_payload(incomplete)
    ot.encode_payload(incomplete, require=False)  # explicitly allowed


def test_short_payload_is_padded_with_zero_bytes():
    full = ot.encode_payload(build())
    decoded = ot.decode_payload(full[:100])
    assert decoded["material"] == "PETG"
    assert decoded["max_dry_temp"] == 0


# ---------------------------------------------------------------------------
# Version policy
# ---------------------------------------------------------------------------


def test_newer_minor_version_warns_but_parses():
    warning = ot.check_version(float(ot.SPEC_VERSION) + 0.001)
    assert warning and "newer than the bundled spec" in warning


def test_newer_major_version_is_refused():
    with pytest.raises(ot.UnsupportedVersionError, match="newer major"):
        ot.check_version(2.000)


def test_same_version_is_silent():
    assert ot.check_version(float(ot.SPEC_VERSION)) is None


# ---------------------------------------------------------------------------
# NDEF
# ---------------------------------------------------------------------------


def test_ndef_record_round_trips():
    record = ot.NdefRecord(ot.TNF_MEDIA, b"application/x-test", b"hello")
    parsed = ot.parse_ndef_message(ot.build_ndef_message([record]))
    assert len(parsed) == 1
    assert parsed[0].mime == "application/x-test"
    assert parsed[0].payload == b"hello"


def test_long_payload_uses_the_four_byte_length_form():
    big = ot.NdefRecord(ot.TNF_MEDIA, b"application/x-test", b"\x01" * 300)
    encoded = big.encode(first=True, last=True)
    assert not encoded[0] & 0x10, "SR must be clear for a payload over 255 bytes"
    assert ot.parse_ndef_message(encoded)[0].payload == b"\x01" * 300


def test_multiple_records_set_message_begin_and_end():
    records = [
        ot.NdefRecord(ot.TNF_MEDIA, b"a/b", b"1"),
        ot.NdefRecord(ot.TNF_MEDIA, b"c/d", b"2"),
    ]
    encoded = ot.build_ndef_message(records)
    assert encoded[0] & 0x80, "first record needs MB"
    assert not encoded[0] & 0x40, "first record must not claim ME"
    assert [r.payload for r in ot.parse_ndef_message(encoded)] == [b"1", b"2"]


def test_tlv_round_trips():
    message = ot.build_ndef_message([ot.NdefRecord(ot.TNF_MEDIA, b"a/b", b"x")])
    wrapped = ot.wrap_tlv(message)
    assert wrapped[0] == 0x03 and wrapped[-1] == 0xFE
    assert ot.unwrap_tlv(wrapped) == message


def test_tlv_skips_other_tlvs_to_find_the_ndef_one():
    message = ot.build_ndef_message([ot.NdefRecord(ot.TNF_MEDIA, b"a/b", b"x")])
    # A lock-control TLV (0x01, 3 bytes) ahead of the NDEF TLV.
    data = b"\x01\x03\xaa\xbb\xcc" + ot.wrap_tlv(message)
    assert ot.unwrap_tlv(data) == message


def test_missing_ndef_tlv_is_reported():
    with pytest.raises(ot.OpenTagError, match="no NDEF TLV"):
        ot.unwrap_tlv(b"\x01\x03\xaa\xbb\xcc\xfe")


def test_truncated_record_is_reported():
    record = ot.NdefRecord(ot.TNF_MEDIA, b"a/b", b"12345")
    encoded = bytearray(record.encode(first=True, last=True))
    encoded[2] = 99  # claim a longer payload than is present
    with pytest.raises(ot.OpenTagError, match="payload bytes"):
        ot.parse_ndef_message(bytes(encoded))


# ---------------------------------------------------------------------------
# Whole tags
# ---------------------------------------------------------------------------


def test_tag_round_trips_every_standard_field():
    fields = build(
        serial="SPL-000142",
        mfg_date="2026-11-02",
        empty_spool_weight=215,
        measured_weight=1004,
        measured_length=330,
        max_dry_temp=65,
        dry_time=8,
        td=4.5,
    )
    got = ot.decode_tag(ot.build_tag(fields, tag_type="NTAG216"))
    for key, value in fields.items():
        assert got.fields[key] == value, key
    assert got.warnings == []


def test_standard_record_comes_first_so_any_reader_finds_it():
    image = ot.build_tag(build(), ot.GuardRecord(remaining_g=500), tag_type="NTAG216")
    records = ot.decode_tag(image).records
    assert records[0].mime == ot.OPENTAG_MIME


def test_a_tag_without_an_opentag_record_is_rejected():
    other = ot.wrap_tlv(
        ot.build_ndef_message([ot.NdefRecord(ot.TNF_MEDIA, b"text/plain", b"hi")])
    )
    with pytest.raises(ot.OpenTagError, match="not an OpenTag3D tag"):
        ot.decode_tag(other)


def test_oversized_image_suggests_a_tag_that_would_hold_it():
    huge = ot.GuardRecord(remaining_g=1, unknown={"pad": "x" * 600})
    with pytest.raises(ot.OpenTagError, match="NTAG216 would hold it"):
        ot.build_tag(build(), huge, tag_type="NTAG215")


def test_oversized_for_every_known_tag_says_to_store_less():
    huge = ot.GuardRecord(remaining_g=1, unknown={"pad": "x" * 5000})
    with pytest.raises(ot.OpenTagError, match="Store less"):
        ot.build_tag(build(), huge, tag_type="NTAG216")


# ---------------------------------------------------------------------------
# Tag types: universal by default, extensible later
# ---------------------------------------------------------------------------


def test_default_tag_type_is_the_universal_baseline():
    assert ot.DEFAULT_TAG_TYPE == "NTAG215"
    assert ot.capacity_of(ot.DEFAULT_TAG_TYPE) == ot.MIN_COMPLIANT_CAPACITY


def test_a_full_record_fits_the_default_tag_with_headroom():
    image = ot.build_tag(build(), FULL_GUARD)  # no tag_type: uses the default
    assert ot.spare_capacity(image) > 100


def test_a_bigger_tag_can_be_registered_without_touching_the_codec():
    try:
        ot.register_tag_type("NTAG-TEST-BIG", 4096)
        assert ot.capacity_of("NTAG-TEST-BIG") == 4096
        roomy = ot.GuardRecord(remaining_g=1, unknown={"pad": "x" * 600})
        image = ot.build_tag(build(), roomy, tag_type="NTAG-TEST-BIG")
        assert ot.spare_capacity(image, "NTAG-TEST-BIG") > 3000
    finally:
        ot.TAG_TYPES.pop("NTAG-TEST-BIG", None)


def test_a_tag_too_small_for_the_standard_is_refused():
    with pytest.raises(ot.OpenTagError, match="requires at least 504"):
        ot.register_tag_type("NTAG213", 144)
    assert "NTAG213" not in ot.TAG_TYPES


def test_a_small_tag_can_be_registered_deliberately():
    try:
        ot.register_tag_type("NTAG213", 144, allow_noncompliant=True)
        assert ot.capacity_of("NTAG213") == 144
    finally:
        ot.TAG_TYPES.pop("NTAG213", None)


def test_unknown_tag_type_lists_the_known_ones():
    with pytest.raises(ot.OpenTagError, match="register_tag_type"):
        ot.capacity_of("NTAG999")


def test_guard_mime_is_kept_short_to_save_tag_bytes():
    # The type string is paid on every tag, so it stays terse.
    assert len(ot.GUARD_MIME) <= 20


def test_extra_records_survive_a_read():
    url = ot.NdefRecord(ot.TNF_WELL_KNOWN, b"U", b"\x04example.com/spool/142")
    got = ot.decode_tag(ot.build_tag(build(), extra=[url], tag_type="NTAG216"))
    assert len(got.spare_records) == 1
    assert got.spare_records[0].payload.endswith(b"spool/142")


def test_a_real_tag_fits_an_ntag215_with_room_to_spare():
    image = ot.build_tag(build(), FULL_GUARD, tag_type="NTAG215")
    assert ot.spare_capacity(image, "NTAG215") > 0
    assert ot.spare_capacity(image, "NTAG216") > 400


# ---------------------------------------------------------------------------
# The guard record
# ---------------------------------------------------------------------------

FULL_GUARD = ot.GuardRecord(
    remaining_g=742.5,
    remaining_at="2026-12-16T18:55:00Z",
    delivered_g=258.0,
    claimed_g=265.0,
    prints=3,
    dry_cycles=2,
    dried_on="2026-12-10",
    purchased_on="2026-11-02",
    cost=24.99,
    currency="USD",
    opened_on="2026-11-05",
)


def test_guard_record_round_trips_all_five_data_categories():
    got = ot.decode_tag(ot.build_tag(build(), FULL_GUARD, tag_type="NTAG216")).guard
    assert got.remaining_g == 742.5 and got.remaining_at == "2026-12-16T18:55:00Z"
    assert got.delivered_g == 258.0 and got.claimed_g == 265.0 and got.prints == 3
    assert got.dry_cycles == 2 and got.dried_on == "2026-12-10"
    assert got.purchased_on == "2026-11-02" and got.cost == 24.99
    assert got.currency == "USD"
    assert got.opened_on == "2026-11-05"


def test_accuracy_is_delivered_over_claimed():
    assert ot.GuardRecord(delivered_g=258, claimed_g=265).accuracy == 0.9736
    # The 2026-11-19 spool: reported 105 g, gave up 84.5 g.
    assert ot.GuardRecord(delivered_g=84.5, claimed_g=105).accuracy == pytest.approx(
        0.8048, abs=1e-4
    )


def test_accuracy_is_none_without_both_figures():
    assert ot.GuardRecord(delivered_g=100).accuracy is None
    assert ot.GuardRecord(claimed_g=100).accuracy is None
    assert ot.GuardRecord(delivered_g=100, claimed_g=0).accuracy is None


def test_cost_per_gram_and_cost_of_a_print():
    record = ot.GuardRecord(cost=24.99, claimed_g=1000)
    assert record.cost_per_gram == pytest.approx(0.02499)
    assert record.cost_of(258) == 6.45


def test_cost_is_none_without_a_price():
    assert ot.GuardRecord(claimed_g=1000).cost_per_gram is None
    assert ot.GuardRecord(claimed_g=1000).cost_of(100) is None


def test_a_spool_that_has_only_been_weighed_is_still_valid():
    record = ot.GuardRecord(remaining_g=812.0, remaining_at="2026-12-16T19:00:00Z")
    got = ot.decode_tag(ot.build_tag(build(), record, tag_type="NTAG215")).guard
    assert got.remaining_g == 812.0
    assert got.dry_cycles is None and got.cost is None


def test_empty_guard_record_writes_no_second_record():
    image = ot.build_tag(build(), ot.GuardRecord(), tag_type="NTAG215")
    assert [r.mime for r in ot.decode_tag(image).records] == [ot.OPENTAG_MIME]


def test_no_guard_record_decodes_to_an_empty_one():
    got = ot.decode_tag(ot.build_tag(build(), tag_type="NTAG215"))
    assert got.guard.is_empty()
    assert got.guard.remaining_g is None


def test_unknown_keys_from_a_newer_writer_are_preserved():
    """A read-modify-write here must not destroy a field it does not know."""
    forward = dict(FULL_GUARD.to_dict())
    forward["zz"] = "something new"
    forward["v"] = ot.GUARD_SCHEMA + 1
    image = ot.build_tag(build(), forward, tag_type="NTAG216")

    got = ot.decode_tag(image)
    assert got.guard.unknown["zz"] == "something new"
    assert any("newer than this build" in w for w in got.warnings)

    # Rewrite it and confirm the unknown field is still there.
    got.guard.remaining_g = 100.0
    again = ot.decode_tag(ot.build_tag(build(), got.guard, tag_type="NTAG216"))
    assert again.guard.unknown["zz"] == "something new"
    assert again.guard.remaining_g == 100.0


def test_guard_record_uses_short_keys_to_save_tag_space():
    stored = json.loads(ot._guard_payload(FULL_GUARD).decode())
    assert "rg" in stored and "remaining_g" not in stored
    assert stored["v"] == ot.GUARD_SCHEMA


def test_unreadable_guard_record_warns_rather_than_failing_the_scan():
    broken = ot.NdefRecord(ot.TNF_MEDIA, ot.GUARD_MIME.encode(), b"not json at all")
    image = ot.build_tag(build(), extra=[broken], tag_type="NTAG216")
    got = ot.decode_tag(image)
    assert got.fields["material"] == "PETG", "the standard record still reads"
    assert any("unreadable" in w for w in got.warnings)


# ---------------------------------------------------------------------------
# Into the guard: a tag reading becomes an entered amount
# ---------------------------------------------------------------------------

import guard_ledger

SERIAL = '00M00A000000000'


def tray(label='AMS1-A', type_='PETG', colour='Translucent Purple'):
    return {'label': label, 'type': type_, 'colour': colour}


def tag_with(remaining, material='PETG', colour='Translucent Purple'):
    return ot.decode_tag(
        ot.build_tag(build(material=material, color_name=colour),
                     ot.GuardRecord(remaining_g=remaining,
                                    remaining_at='2026-12-16T19:00:00Z'))
    )


def test_a_reading_is_entered_as_an_amount_the_printer_cannot_measure(state):
    grams = ot.enter_reading(SERIAL, tray(), tag_with(742.5))
    assert grams == 742.5
    book = guard_ledger.fg.load_state()['spools'][SERIAL]
    assert book['AMS1-A']['grams'] == 742.5
    assert book['AMS1-A']['first'] == 742.5


def test_an_entered_reading_records_that_it_came_from_a_tag(state):
    ot.enter_reading(SERIAL, tray(), tag_with(500))
    assert guard_ledger.fg.load_state()['spools'][SERIAL]['AMS1-A']['source'] == 'tag'


def test_a_typed_amount_keeps_the_shape_it_had_before_tags_existed(state):
    guard_ledger.enter(SERIAL, tray(), 300)
    entry = guard_ledger.fg.load_state()['spools'][SERIAL]['AMS1-A']
    assert 'source' not in entry


def test_a_tag_for_another_filament_is_refused(state):
    with pytest.raises(ot.OpenTagError, match='not for this tray'):
        ot.enter_reading(SERIAL, tray(type_='PLA'), tag_with(742.5, material='PETG'))
    assert not guard_ledger.fg.load_state().get('spools', {}).get(SERIAL)


def test_a_mismatched_tag_can_be_entered_deliberately(state):
    grams = ot.enter_reading(SERIAL, tray(type_='PLA'), tag_with(742.5), force=True)
    assert grams == 742.5


def test_a_tag_never_written_with_an_amount_is_refused(state):
    blank = ot.decode_tag(ot.build_tag(build()))
    with pytest.raises(ot.OpenTagError, match='no remaining amount'):
        ot.enter_reading(SERIAL, tray(), blank)


def test_mismatch_explains_itself():
    assert ot.mismatch(tag_with(100, material='PETG'), tray(type_='PLA')) == \
        'the tag is PETG, the tray holds PLA'
    assert ot.mismatch(tag_with(100), tray()) is None


def test_material_modifier_does_not_break_the_match():
    # OpenTag3D keeps "PETG" and "CF" apart; the guard's type is one word.
    contents = ot.decode_tag(ot.build_tag(build(material='PETG', material_mod='CF'),
                                          ot.GuardRecord(remaining_g=1)))
    assert ot.mismatch(contents, tray(type_='PETG')) is None
    assert ot.tray_identity(contents)[0] == 'PETG'


def test_after_a_print_the_record_counts_down_and_learns():
    contents = tag_with(742.5)
    record = ot.after_print(contents, used_g=85.3, claimed_g=90.0)
    assert record.remaining_g == 657.2
    assert record.delivered_g == 85.3 and record.claimed_g == 90.0
    assert record.prints == 1
    again = ot.after_print(contents, used_g=10.0, claimed_g=10.0)
    assert again.prints == 2 and again.delivered_g == 95.3


def test_a_spool_cannot_count_below_empty():
    contents = tag_with(20.0)
    assert ot.after_print(contents, used_g=85.3).remaining_g == 0.0


# ---------------------------------------------------------------------------
# A tag that was read, changed and written back
# ---------------------------------------------------------------------------


def test_a_rewrite_changes_nothing_but_the_guards_record_and_the_fields_named():
    # A newer OpenTag3D may use bytes this spec leaves out, 0x0C to 0x1A among them.
    payload = bytearray(ot.encode_payload(build()))
    payload[0x0C:0x10] = b"\xde\xad\xbe\xef"
    payload += b"later"
    url = ot.NdefRecord(ot.TNF_WELL_KNOWN, b"U", b"\x04example.com", id=b"x1")
    old = ot.NdefRecord(ot.TNF_MEDIA, ot.GUARD_MIME.encode(), b'{"v":1,"rg":5,"zz":[1]}')
    records = [url, ot.NdefRecord(ot.TNF_MEDIA, ot.OPENTAG_MIME.encode(), bytes(payload)), old]
    got = ot.decode_tag(ot.image_of(records, "NTAG216"))
    got.guard.remaining_g = 4.0
    again = ot.decode_tag(ot.rewrite(got, got.guard, fields={"weight": 750}, tag_type="NTAG216"))
    payload[0x5E:0x60] = (750).to_bytes(2, "big")
    assert again.records[0] == url and again.records[1].payload == bytes(payload)
    assert again.guard.remaining_g == 4.0 and again.guard.unknown == {"zz": [1]}


@pytest.mark.parametrize("cut", [n for n in range(1, 40) if n != 26])  # 26: between the two records
def test_a_message_that_ends_anywhere_is_an_error_in_words(cut):
    whole = ot.build_ndef_message([ot.NdefRecord(ot.TNF_MEDIA, b"a/b", b"x" * 300, b"id"),
                                   ot.NdefRecord(ot.TNF_MEDIA, b"c/d", b"y" * 20)])
    with pytest.raises(ot.OpenTagError):
        ot.parse_ndef_message(whole[:-cut])
    with pytest.raises(ot.OpenTagError):
        ot.parse_ndef_message(whole[:cut])


@pytest.mark.parametrize(
    "record",
    ['{"rg":-5}', '{"rg":"many"}', '{"rg":NaN}', '{"rg":1e99}', '{"rg":true}', '{"rt":"yesterday"}',
     '{"dc":-1}', '{"dd":"soon"}', '{"cu":"\\u0007"}', '{"pc":[1]}'],
)
def test_a_value_no_spool_can_have_is_left_out_and_said(record):
    broken = ot.NdefRecord(ot.TNF_MEDIA, ot.GUARD_MIME.encode(), record.encode())
    got = ot.decode_tag(ot.build_tag(build(), extra=[broken], tag_type="NTAG216"))
    assert got.guard.is_empty() and any("left out" in w for w in got.warnings)


def test_a_modifier_the_tray_names_has_to_be_on_the_tag():
    def tag(material, mod):
        return ot.decode_tag(ot.build_tag(build(material=material, material_mod=mod)))

    assert ot.mismatch(tag("PETG", "CF"), tray(type_="PETG-CF")) is None
    assert ot.mismatch(tag("PETG", ""), tray(type_="PETG-CF")) == "the tag is PETG, the tray holds PETG-CF"
    assert ot.mismatch(tag("PETG", "GF"), tray(type_="PETG-CF")) == "the tag is PETG-GF, the tray holds PETG-CF"


def test_a_new_tag_for_a_tray_holds_what_the_standard_asks_for():
    held = dict(tray(type_="PETG-CF", colour="#8A2BE2"), weight=750.0)
    got = ot.decode_tag(ot.new_tag(held, ot.GuardRecord(remaining_g=700), {"temp": 245, "density": 1.3}))
    assert ot.mismatch(got, held) is None and got.fields["color_1"] == "8A2BE2FF"
    assert [got.fields[k] for k in ("weight", "diameter", "print_temp", "bed_temp", "density")] == [750, 1.75, 245, 80, 1.3]
    assert all(got.fields[k] for k in ot.SPEC.required_ids)
    entered = ot.decode_tag(ot.new_tag(dict(held, weight=312.0, entered=1.0), ot.GuardRecord()))
    assert entered.fields["weight"] == 1000, "the grams first typed are no full spool's"


def test_what_a_print_costs_goes_by_the_full_spool_not_by_what_was_left_when_tagged():
    got = ot.decode_tag(ot.build_tag(build(weight=1000), ot.GuardRecord(cost=25.0, claimed_g=400)))
    assert got.cost_of(100) == 2.5


def test_a_tag_the_printer_measures_is_not_entered(state):
    with pytest.raises(ot.OpenTagError, match="the printer measures AMS1-A itself"):
        ot.enter_reading(SERIAL, dict(tray(), grams=655.0), tag_with(742.5))
    assert not guard_ledger.fg.load_state().get("spools", {}).get(SERIAL)
