"""
uptime-cli — command-line wrapper for the Uptime.com API

Responses are cached for 10 minutes to stay within API rate limits.
Cache lives at ~/.cache/uptime-cli/cache.pkl and survives across invocations.

Environment:
    UPTIME_API_KEY  Required. Get one at https://uptime.com/api/tokens

Usage (CLI):
    uptime-cli outages [--ongoing] [--search TERM]
    uptime-cli checks  [--paused]  [--search TERM] [--save-all]
    uptime-cli --no-cache --subaccount ID <command>

Usage (library):
    from uptime import Uptime
    client = Uptime()
    client.outages(params={"ongoing": "true"})
"""

import argparse
import json
import os
import pickle
import re
import sys
import time
from pathlib import Path

import requests


class Uptime:
    def __init__(self, enable_cache: bool = True) -> None:
        self.api_url = "https://uptime.com/api/v1/"

        api_key = os.environ.get("UPTIME_API_KEY")
        if api_key is None:
            raise ValueError(
                "UPTIME_API_KEY environment variable not set.\n"
                "Get a key at https://uptime.com/api/tokens then run:\n"
                "  export UPTIME_API_KEY=<key>"
            )

        self.headers: dict = {
            "Content-Type": "application/json",
            "Authorization": f"Token {api_key}",
        }

        cache_dir = Path.home() / ".cache" / "uptime-cli"
        cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_file: Path = cache_dir / "cache.pkl"
        self.cache_duration = 600  # 10-minute TTL matches Uptime.com rate-limit window
        self.enable_cache = enable_cache
        self._dirty = False

        self.cache: dict = {}
        if self.enable_cache:
            self._load_cache()

    # ── headers ──────────────────────────────────────────────────────────────

    def set_additional_headers(self, additional_headers: dict) -> None:
        """Merge extra headers into every subsequent request (e.g. X-Subaccount)."""
        self.headers.update(additional_headers)

    # ── cache management ─────────────────────────────────────────────────────

    def disable_caching(self) -> None:
        self.enable_cache = False

    def enable_caching(self) -> None:
        self.enable_cache = True

    def flush_cache(self) -> None:
        """Wipe the entire cache and persist the empty state."""
        self.cache = {}
        self._save_cache()
        print("Cache flushed.")

    def flush_expired_cache_items(self) -> None:
        """Remove entries that have exceeded the TTL without touching live ones."""
        if not self.enable_cache:
            return
        now = time.time()
        stale = [k for k, (_, ts) in self.cache.items() if now - ts > self.cache_duration]
        for key in stale:
            del self.cache[key]
        if stale:
            print(f"Flushed {len(stale)} expired cache item(s).")
            self._save_cache()

    def display_cache_expiry_times(self) -> None:
        now = time.time()
        for key, (_, ts) in self.cache.items():
            remaining = self.cache_duration - (now - ts)
            status = f"expires in {remaining:.0f}s" if remaining > 0 else "expired"
            print(f"{key}: {status}")

    def get_cache_item_expiry_time(self, endpoint: str, params: dict | None = None) -> float | None:
        """Return seconds until a cached entry expires, or None if not cached."""
        key = self._make_cache_key(endpoint, params)
        if key in self.cache:
            _, ts = self.cache[key]
            return self.cache_duration - (time.time() - ts)
        return None

    def _make_cache_key(self, endpoint: str, params: dict | None) -> tuple:
        return (endpoint, frozenset((params or {}).items()))

    def _load_cache(self) -> None:
        try:
            with open(self.cache_file, "rb") as f:
                self.cache = pickle.load(f)
        except (EOFError, FileNotFoundError):
            self.cache = {}

    def _save_cache(self) -> None:
        if self.enable_cache:
            with open(self.cache_file, "wb") as f:
                pickle.dump(self.cache, f)
            self._dirty = False

    def _update_cache(self, cache_key: tuple, data: dict) -> None:
        self.cache[cache_key] = (data, time.time())
        self._dirty = True  # defer disk write until end of paginated fetch

    def close(self) -> None:
        self.flush_expired_cache_items()
        if self._dirty:
            self._save_cache()

    # ── HTTP ─────────────────────────────────────────────────────────────────

    def _call(
        self,
        page: int = 1,
        page_size: int = 100,
        endpoint: str = "",
        params: dict | None = None,
    ) -> dict:
        params = {**(params or {}), "page": page, "page_size": page_size}

        if "X-Subaccount" in self.headers:
            print(f"Subaccount: {self.headers['X-Subaccount']}")

        cache_key = self._make_cache_key(endpoint, params)

        if self.enable_cache:
            cached = self.cache.get(cache_key)
            if cached and time.time() - cached[1] < self.cache_duration:
                remaining = self.cache_duration - (time.time() - cached[1])
                print(f"Page {page}: cache hit (expires in {remaining:.0f}s).")
                return cached[0]

        print(f"Page {page}: fetching from API.")

        # Retry loop is capped at 10 to prevent infinite spinning if the API
        # keeps rate-limiting without a parseable retry-after value.
        for attempt in range(10):
            response = requests.get(self.api_url + endpoint, headers=self.headers, params=params)
            if response.status_code != 200:
                print(f"API error {response.status_code}: {response.text}")
                return {}

            data = response.json()
            messages = data.get("messages", {})
            if messages.get("error_code") == "API_RATE_LIMIT":
                msg = messages.get("error_message", "")
                match = re.search(r"retry in (\d+) seconds", msg)
                wait = int(match.group(1)) if match else 5
                print(f"Rate limited (attempt {attempt + 1}/10). Retrying in {wait}s.")
                time.sleep(wait)
                continue

            self._update_cache(cache_key, data)
            return data

        print("Rate-limit retry cap reached.")
        return {}

    def get(self, endpoint: str, params: dict | None = None) -> list:
        params = params or {}
        if params.get("search"):
            print(f"Searching: {params['search']}")
        if not self.enable_cache:
            print("Caching DISABLED")

        all_items: list = []
        page = params.get("page", 1)
        while True:
            try:
                response = self._call(endpoint=endpoint, page=page, params=params)
                results = response.get("results")
                if not results:
                    break
                all_items.extend(results)
                if not response.get("next"):
                    break
                page += 1
            except requests.RequestException as e:
                print(f"Request error on {endpoint}: {e}")
                break

        # Write cache once after all pages are fetched rather than per-page
        if self._dirty:
            self._save_cache()

        return all_items

    # ── API methods ───────────────────────────────────────────────────────────

    def outages(self, params: dict | None = None) -> list:
        params = params or {}
        if params:
            print(f"Outage filters: {json.dumps(params, indent=2)}")
        results = self.get("outages/", params)
        print(f"\nTotal outages: {len(results)}\n")
        for o in results:
            print(
                f"PK: {o['pk']}\n"
                f"  name:          {o['check_name']}\n"
                f"  address:       {o['check_address']}\n"
                f"  started:       {o['created_at']}\n"
                f"  resolved:      {o['resolved_at']}\n"
                f"  duration_secs: {o['duration_secs']}\n"
                f"  state_is_up:   {o['state_is_up']}\n"
                f"  locations_down:{o['num_locations_down']}\n"
            )
            for alert in o.get("all_alerts", []):
                print(
                    f"  alert location: {alert['location']}\n"
                    f"  alert output:   {alert['output'].replace('\n', ' ')}\n"
                )
        return results

    def checks(self, params: dict | None = None, output: bool = True) -> list:
        params = params or {}
        if params:
            print(f"Check filters: {json.dumps(params, indent=2)}")
        results = self.get("checks/", params)
        print(f"Total checks: {len(results)}")
        if output:
            for c in results:
                print(
                    f"pk: {c['pk']}\n"
                    f"  name:                {c['name']}\n"
                    f"  is_paused:           {c['is_paused']}\n"
                    f"  is_under_maintenance:{c['is_under_maintenance']}\n"
                    f"  state_changed_at:    {c['state_changed_at']}\n"
                )
        return results

    def checks_save_all(self, params: dict | None = None) -> None:
        """Save every check to checks/{pk}_check.json and checks/{pk}_script.json."""
        os.makedirs("checks", exist_ok=True)
        results = self.checks(params=params, output=False)
        for c in results:
            pk = c["pk"]
            with open(f"checks/{pk}_check.json", "w") as f:
                json.dump(c, f, indent=2)
            # Script stored as a proper JSON object rather than two sequential dumps
            with open(f"checks/{pk}_script.json", "w") as f:
                json.dump({"name": c["name"], "script": c["msp_script"]}, f, indent=2)
            print(f"Saved {pk} — {c['name']}")


# ── CLI ───────────────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="uptime-cli",
        description="Command-line wrapper for the Uptime.com API.",
    )
    parser.add_argument("--no-cache", action="store_true", help="Disable response caching.")
    parser.add_argument("--subaccount", metavar="ID", help="Scope all calls to a subaccount ID.")

    sub = parser.add_subparsers(dest="command", required=True)

    out = sub.add_parser("outages", help="List outages.")
    out.add_argument("--ongoing", action="store_true", help="Only show currently open outages.")
    out.add_argument("--search", metavar="TERM", help="Filter outages by search term.")

    chk = sub.add_parser("checks", help="List or export monitoring checks.")
    chk.add_argument("--paused", action="store_true", help="Only show paused checks.")
    chk.add_argument("--search", metavar="TERM", help="Filter checks by search term.")
    chk.add_argument("--save-all", action="store_true", help="Save all check configs to checks/.")

    return parser


def main() -> None:
    args = _build_parser().parse_args()

    try:
        client = Uptime(enable_cache=not args.no_cache)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    if args.subaccount:
        client.set_additional_headers({"X-Subaccount": args.subaccount})

    try:
        if args.command == "outages":
            params: dict = {}
            if args.ongoing:
                params["ongoing"] = "true"  # Uptime.com API requires string "true", not bool
            if args.search:
                params["search"] = args.search
            client.outages(params=params)

        elif args.command == "checks":
            params = {}
            if args.paused:
                params["is_paused"] = "true"  # Uptime.com API requires string "true", not bool
            if args.search:
                params["search"] = args.search
            if args.save_all:
                client.checks_save_all(params=params)
            else:
                client.checks(params=params)
    finally:
        client.close()


if __name__ == "__main__":
    main()
