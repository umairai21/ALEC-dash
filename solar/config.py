"""Settings, read from the .env file in the project folder."""

import os
from dataclasses import dataclass, field
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class ConfigError(Exception):
    """A required setting is missing or invalid."""


def load_env(path: Path) -> dict[str, str]:
    """Read simple KEY=value lines, with optional quotes around the value."""
    values = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


@dataclass(frozen=True)
class Settings:
    # repr=False keeps secrets out of logs and error messages.
    api_key: str = field(repr=False)
    username: str = field(repr=False)
    password: str = field(repr=False)
    database_url: str = field(repr=False)
    max_calls_per_minute: int = 60
    daily_reserve: int = 20_000


def get_settings(path: Path = ENV_FILE) -> Settings:
    """Load settings. Real environment variables win over .env."""
    env = {**load_env(path), **os.environ}
    required = ("VCOM_API_KEY", "VCOM_USERNAME", "VCOM_PASSWORD", "DATABASE_URL")
    missing = [name for name in required if not env.get(name)]
    if missing:
        raise ConfigError(f"Missing in .env: {', '.join(missing)}")
    try:
        per_minute = int(env.get("VCOM_MAX_CALLS_PER_MINUTE") or 60)
        reserve = int(env.get("VCOM_DAILY_RESERVE") or 20_000)
    except ValueError:
        raise ConfigError("VCOM_MAX_CALLS_PER_MINUTE and VCOM_DAILY_RESERVE "
                          "must be whole numbers") from None
    if per_minute < 1 or reserve < 0:
        raise ConfigError("VCOM_MAX_CALLS_PER_MINUTE must be at least 1 and "
                          "VCOM_DAILY_RESERVE at least 0")
    return Settings(*(env[name] for name in required), per_minute, reserve)
