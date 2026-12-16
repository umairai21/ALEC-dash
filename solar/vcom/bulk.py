"""Turn a VCOM bulk response into rows for the measurements table."""

from datetime import datetime, timezone

SOURCE = "vcom"
SYSTEM_DEVICE = "system"  # device_id used for values that belong to the whole site


def to_utc(timestamp: str) -> datetime:
    """Convert an ISO-8601 timestamp with offset to UTC."""
    parsed = datetime.fromisoformat(timestamp)
    if parsed.tzinfo is None:
        raise ValueError(f"Timestamp has no UTC offset: {timestamp}")
    return parsed.astimezone(timezone.utc)


def parse_bulk(system_key: str, data: dict, resolution: str) -> list[dict]:
    """Return one row per value. Missing (null) values are skipped.

    Skipping nulls means a late, empty answer can never overwrite a good value.
    The 'calculations' group is ignored here: it holds daily values.
    """
    rows = []

    def add(timestamp: str, device_id: str, values: dict) -> None:
        for abbreviation, value in values.items():
            is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
            if abbreviation == "INTERVAL" or not is_number:
                continue
            rows.append({
                "source": SOURCE, "system_key": system_key, "device_id": device_id,
                "abbreviation": abbreviation, "timestamp_utc": to_utc(timestamp),
                "value": float(value), "resolution": resolution,
            })

    for timestamp, values in (data.get("basics") or {}).items():
        add(timestamp, SYSTEM_DEVICE, values)
    for timestamp, inverters in (data.get("inverters") or {}).items():
        for device_id, values in inverters.items():
            add(timestamp, device_id, values)
    return rows
