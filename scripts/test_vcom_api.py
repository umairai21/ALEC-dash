"""Read-only VCOM connection test: session, systems, one abbreviations list.

Makes three GET requests and never prints credentials or personal profile data.
Run from the project folder:  .venv/Scripts/python scripts/test_vcom_api.py
"""

import sys

import httpx

from solar.config import ENV_FILE, load_env

BASE_URL = "https://api.meteocontrol.de/v2/"
REQUIRED = ("VCOM_API_KEY", "VCOM_USERNAME", "VCOM_PASSWORD")


def get(client: httpx.Client, path: str):
    """GET one endpoint, show status and rate-limit headers, return its data."""
    response = client.get(path)
    print(f"\nGET {path} -> {response.status_code}")
    for name, value in response.headers.items():
        if name.lower().startswith("x-ratelimit"):
            print(f"  {name}: {value}")
    if response.status_code != 200:
        sys.exit(f"Stopped: {path} returned HTTP {response.status_code}.")
    return response.json()["data"]


def main(transport: httpx.BaseTransport | None = None) -> None:
    env = load_env(ENV_FILE)
    missing = [name for name in REQUIRED if not env.get(name)]
    if missing:
        sys.exit(f"Missing in .env: {', '.join(missing)}")

    with httpx.Client(
        base_url=BASE_URL,
        headers={"X-API-KEY": env["VCOM_API_KEY"]},
        auth=httpx.BasicAuth(env["VCOM_USERNAME"], env["VCOM_PASSWORD"]),
        timeout=30,
        transport=transport,
    ) as client:
        user = get(client, "session")["user"]
        print(f"  Login OK. hasVcom={user.get('hasVcom')}, timezone={user.get('timezone')}")

        systems = get(client, "systems")
        print(f"  {len(systems)} systems:")
        for system in systems:
            print(f"    {system['key']}  {system['name']}")
        if not systems:
            sys.exit("No systems are visible to this account.")

        key = systems[0]["key"]
        abbreviations = get(client, f"systems/{key}/basics/abbreviations")
        print(f"  {key}: {', '.join(abbreviations)}")


if __name__ == "__main__":
    try:
        main()
    except httpx.RequestError as error:
        sys.exit(f"Could not reach the VCOM API: {type(error).__name__}")
