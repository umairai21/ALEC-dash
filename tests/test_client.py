"""API client tests with mocked responses. Nothing here contacts VCOM."""

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest

from solar.config import Settings
from solar.vcom.client import (DailyBudgetReached, VcomAuthError, VcomClient, VcomError,
                               VcomForbidden)


def make_client(answers, **settings):
    """Client whose GET answers come from a list. Records requests and waits."""
    requests, waits, answers = [], [], iter(answers)

    def handler(request):
        requests.append(request)
        if request.url.path == "/v2/login":
            # Like the real API: logins have their own, much lower counters.
            return httpx.Response(200, json={"access_token": f"token{len(requests)}"},
                                  headers={"X-RateLimit-Remaining-Day": "7196",
                                           "X-RateLimit-Remaining-Minute": "7"})
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    client = VcomClient(Settings("key", "user", "secret", "db", **settings),
                        transport=httpx.MockTransport(handler),
                        sleep=waits.append, clock=lambda: 0.0)
    return client, requests, waits


def ok(data="x", **headers):
    return httpx.Response(200, json={"data": data},
                          headers={name.replace("_", "-"): v for name, v in headers.items()})


def test_logs_in_once_and_returns_data():
    client, requests, _ = make_client([ok([1]), ok([2])])
    assert client.get("systems", from_="a") == [1]
    assert client.get("systems") == [2]
    assert [request.method for request in requests] == ["POST", "GET", "GET"]
    assert requests[0].url.path == "/v2/login"
    assert requests[1].headers["authorization"] == "Bearer token1"
    assert requests[1].headers["x-api-key"] == "key"
    assert requests[1].url.params["from"] == "a"
    assert client.calls_made == 3


def test_login_counters_are_not_mistaken_for_the_main_quota():
    client, _, waits = make_client([ok(X_RateLimit_Remaining_Day="92904")])
    assert client.get("systems") == "x"
    assert client.remaining_day == 92904
    assert waits == []


def test_expired_token_logs_in_again():
    client, requests, _ = make_client([httpx.Response(401), ok()])
    assert client.get("systems") == "x"
    assert requests[-1].headers["authorization"] == "Bearer token3"


def test_repeated_401_stops():
    client, _, _ = make_client([httpx.Response(401), httpx.Response(401)])
    with pytest.raises(VcomAuthError):
        client.get("systems")


def test_403_is_reported_without_retry():
    client, _, waits = make_client([httpx.Response(403)])
    with pytest.raises(VcomForbidden):
        client.get("alarms")
    assert waits == []


def test_429_waits_for_the_minute_to_reset():
    reset = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=40), usegmt=True)
    limited = httpx.Response(429, headers={"X-RateLimit-Reset-Minute": reset,
                                           "X-RateLimit-Remaining-Minute": "0"})
    client, _, waits = make_client([limited, ok()])
    assert client.get("systems") == "x"
    assert len(waits) == 1
    assert 35 < waits[0] <= 42


def test_server_and_network_errors_are_retried():
    client, _, waits = make_client([httpx.Response(500), httpx.ConnectError("down"), ok()])
    assert client.get("systems") == "x"
    assert waits == [2, 4]


def test_gives_up_after_repeated_errors():
    client, _, _ = make_client([httpx.Response(503)] * 5)
    with pytest.raises(VcomError, match="gave up"):
        client.get("systems")


def test_stops_before_using_up_the_shared_daily_quota():
    client, requests, _ = make_client([ok(X_RateLimit_Remaining_Day="20000")])
    client.get("systems")
    with pytest.raises(DailyBudgetReached):
        client.get("systems")
    assert len(requests) == 2  # login and the first GET only


def test_continues_after_the_daily_quota_resets():
    past = format_datetime(datetime.now(timezone.utc) - timedelta(minutes=1), usegmt=True)
    client, _, _ = make_client(
        [ok(X_RateLimit_Remaining_Day="20000", X_RateLimit_Reset_Day=past), ok()])
    client.get("systems")
    assert client.get("systems") == "x"


def test_pauses_when_the_shared_minute_quota_is_low():
    client, _, waits = make_client([ok(X_RateLimit_Remaining_Minute="30"), ok()])
    client.get("systems")
    client.get("systems")
    assert waits == [60]


def test_own_minute_limit():
    client, _, waits = make_client([ok(), ok()], max_calls_per_minute=2)
    client.get("a")
    client.get("b")
    assert waits == [60]


def test_secrets_are_not_shown():
    assert "secret" not in repr(Settings("key", "user", "secret", "db"))
