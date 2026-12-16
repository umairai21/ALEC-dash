"""Read-only VCOM API client.

The only public request method is get(). The single POST in this file is the
OAuth login, which changes nothing in VCOM.
"""

import logging
import time
from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx

from solar.config import Settings

log = logging.getLogger(__name__)

BASE_URL = "https://api.meteocontrol.de/v2/"
MAX_ATTEMPTS = 5
MINUTE_RESERVE = 30  # calls per minute always left for the key's other user


class VcomError(Exception):
    """The API could not answer a request."""


class VcomAuthError(VcomError):
    """Login failed or the API key was rejected."""


class VcomForbidden(VcomError):
    """This account may not use the endpoint, or the feature is off."""


class DailyBudgetReached(VcomError):
    """Stopped so the other user of the shared key keeps enough calls."""


class VcomClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None,
                 sleep=time.sleep, clock=time.monotonic):
        self._settings = settings
        self._sleep, self._clock = sleep, clock
        self._token: str | None = None
        self._recent_calls: deque[float] = deque()
        self.calls_made = 0
        self.limit_day: int | None = None
        self.remaining_day: int | None = None
        self._remaining_minute: int | None = None
        self._minute_reset: datetime | None = None
        self._day_reset: datetime | None = None
        self._http = httpx.Client(base_url=BASE_URL, timeout=60, transport=transport,
                                  headers={"X-API-KEY": settings.api_key})

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._http.close()

    def get(self, path: str, **params):
        """GET an endpoint and return its data. Use from_ for the 'from' parameter."""
        params = {name.rstrip("_"): value for name, value in params.items()}
        if self._token is None:
            self._login()
        response = self._get_once(path, params)
        if response.status_code == 401:  # the token has probably expired
            self._login()
            response = self._get_once(path, params)
        if response.status_code == 401:
            raise VcomAuthError(f"{path}: not authorised")
        if response.status_code == 403:
            raise VcomForbidden(f"{path}: not available for this account or system")
        if response.status_code != 200:
            raise VcomError(f"{path}: HTTP {response.status_code}")
        body = response.json()
        return body["data"] if isinstance(body, dict) and "data" in body else body

    def _get_once(self, path: str, params: dict) -> httpx.Response:
        return self._send("GET", path, params=params,
                          headers={"Authorization": f"Bearer {self._token}"})

    def _login(self) -> None:
        response = self._send("POST", "login", data={
            "grant_type": "password",
            "username": self._settings.username,
            "password": self._settings.password,
        })
        if response.status_code != 200:
            raise VcomAuthError(f"VCOM login failed: HTTP {response.status_code}")
        self._token = response.json()["access_token"]

    def _send(self, method: str, path: str, **kwargs) -> httpx.Response:
        """Send one request, retrying on 429, server errors and network errors."""
        problem = ""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._wait_for_turn()
            self.calls_made += 1
            wait = 2.0 ** attempt
            try:
                response = self._http.request(method, path, **kwargs)
            except httpx.TransportError as error:
                problem = type(error).__name__
            else:
                is_login = path == "login"
                if not is_login:  # VCOM counts logins separately, with lower limits
                    self._read_limits(response)
                if response.status_code != 429 and response.status_code < 500:
                    return response
                problem = f"HTTP {response.status_code}"
                if response.status_code == 429:
                    wait = 60.0 if is_login else max(wait, self._seconds_to_minute_reset())
                    self._remaining_minute = None  # this wait already covers it
            if attempt < MAX_ATTEMPTS:
                log.warning("%s: %s, trying again in %.0f s", path, problem, wait)
                self._sleep(wait)
        raise VcomError(f"{path}: gave up after {MAX_ATTEMPTS} attempts ({problem})")

    def _wait_for_turn(self) -> None:
        if self._day_reset and datetime.now(timezone.utc) >= self._day_reset:
            self.remaining_day = self._day_reset = None  # a new quota day has started
        if self.remaining_day is not None and self.remaining_day <= self._settings.daily_reserve:
            raise DailyBudgetReached(f"Stopped: only {self.remaining_day} VCOM calls left today")
        # The whole shared key is nearly out of calls for this minute.
        if self._remaining_minute is not None and self._remaining_minute <= MINUTE_RESERVE:
            self._sleep(self._seconds_to_minute_reset())
            self._remaining_minute = None
        # Our own, lower limit.
        now = self._clock()
        while self._recent_calls and now - self._recent_calls[0] >= 60:
            self._recent_calls.popleft()
        if len(self._recent_calls) >= self._settings.max_calls_per_minute:
            self._sleep(60 - (now - self._recent_calls.popleft()))
        self._recent_calls.append(self._clock())

    def _read_limits(self, response: httpx.Response) -> None:
        def moment(name: str) -> datetime | None:
            try:
                return parsedate_to_datetime(response.headers[name])
            except (KeyError, ValueError):
                return None

        def number(name: str) -> int | None:
            value = response.headers.get(name, "")
            return int(value) if value.isdigit() else None

        remaining_day = number("X-RateLimit-Remaining-Day")
        if remaining_day is not None:
            self.remaining_day = remaining_day
            self.limit_day = number("X-RateLimit-Limit-Day")
        self._remaining_minute = number("X-RateLimit-Remaining-Minute")
        self._minute_reset = moment("X-RateLimit-Reset-Minute")
        self._day_reset = moment("X-RateLimit-Reset-Day")

    def _seconds_to_minute_reset(self) -> float:
        if self._minute_reset is None:
            return 60.0
        seconds = (self._minute_reset - datetime.now(timezone.utc)).total_seconds()
        return min(max(seconds, 0) + 1, 61.0)
