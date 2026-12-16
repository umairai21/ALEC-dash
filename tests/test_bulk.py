from datetime import datetime, timezone

import pytest

from solar.vcom.bulk import parse_bulk, to_utc


def test_dubai_midnight_is_the_previous_day_in_utc():
    assert to_utc("2026-12-15T00:00:00+04:00") == datetime(2026, 12, 14, 20, tzinfo=timezone.utc)


def test_timestamp_without_offset_is_rejected():
    with pytest.raises(ValueError):
        to_utc("2026-12-15T00:00:00")


def test_keeps_zeros_and_skips_missing_values():
    moment = "2026-12-15T12:00:00+04:00"
    rows = parse_bulk("ABCDE", {
        "batteries": None,
        "basics": {moment: {"E_Z_EVU": 19.7, "G_M0": None, "INTERVAL": 300}},
        "inverters": {moment: {"Id1": {"P_AC": 0, "E_INT": None}}},
        "calculations": {moment: {"PR": 84.0}},
    }, "interval")
    assert [(row["device_id"], row["abbreviation"], row["value"]) for row in rows] == [
        ("system", "E_Z_EVU", 19.7), ("Id1", "P_AC", 0.0)]
    assert rows[0]["timestamp_utc"] == datetime(2026, 12, 15, 8, tzinfo=timezone.utc)


def test_empty_groups_give_no_rows():
    assert parse_bulk("ABCDE", {"basics": None}, "interval") == []
