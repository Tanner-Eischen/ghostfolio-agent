"""UTC observation times, independent of the server timezone and the cache clock."""

from datetime import UTC, datetime


def quote_age(timestamp: object, now: datetime | None = None) -> float | None:
    try:
        if isinstance(timestamp, (int, float)) and not isinstance(timestamp, bool):
            observed = datetime.fromtimestamp(timestamp, UTC)
        elif isinstance(timestamp, str):
            observed = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        elif isinstance(timestamp, datetime):
            observed = timestamp
        else:
            return None
        if observed.tzinfo is None:
            observed = observed.replace(tzinfo=UTC)
        return ((now or datetime.now(UTC)) - observed).total_seconds()
    except (ValueError, OverflowError, OSError):
        return None


def quote_rows(outputs: list[dict]):
    for result in outputs:
        if "price" in result:
            yield result
        if isinstance(result.get("data"), list):
            for point in result["data"]:
                if isinstance(point, dict) and "price" in point:
                    yield point


def includes_demo_data(outputs: list[dict]) -> bool:
    """Both the source and individual rows can mark synthetic evidence."""
    return any(item.get("is_mock") for item in outputs) or any(
        row.get("is_mock")
        for item in outputs
        for key in ("data", "histories")
        if isinstance(item.get(key), list)
        for row in item[key]
        if isinstance(row, dict)
    )
