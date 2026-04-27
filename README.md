# uptime-cli

Command-line wrapper for the [Uptime.com](https://uptime.com) API. Handles pagination, rate-limit retries (capped at 10 attempts), and 10-minute response caching automatically.

## Requirements

- Python 3.12+
- `UPTIME_API_KEY` environment variable ([get one here](https://uptime.com/api/tokens))

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Usage

```bash
export UPTIME_API_KEY=<your_api_key>
```

### Outages

```bash
# All outages
python uptime.py outages

# Currently open outages only
python uptime.py outages --ongoing

# Search by term
python uptime.py outages --search "example.com"
```

### Checks

```bash
# List all checks
python uptime.py checks

# List paused checks only
python uptime.py checks --paused

# Save all check configs to checks/
python uptime.py checks --save-all
```

### Global flags

```bash
# Disable caching (always fetch live)
python uptime.py --no-cache outages --ongoing

# Scope to a subaccount
python uptime.py --subaccount 202270 checks
```

## Caching

Responses are cached for 10 minutes at `~/.cache/uptime-cli/cache.pkl`. The cache persists across invocations and survives reboots.

```python
client = Uptime()
client.flush_cache()                # wipe everything
client.flush_expired_cache_items()  # prune expired entries only
client.display_cache_expiry_times() # show TTL remaining per entry
```

## Library usage

```python
from uptime import Uptime

client = Uptime(enable_cache=True)

# Active outages
client.outages(params={"ongoing": "true"})

# Paused checks
client.checks(params={"is_paused": "true"})

# Save all check configs to checks/{pk}_check.json and checks/{pk}_script.json
client.checks_save_all()

# Target a subaccount
client.set_additional_headers({"X-Subaccount": "202270"})

# Always call close() when done to flush the cache
client.close()
```

`Uptime.__init__` raises `ValueError` if `UPTIME_API_KEY` is not set, so it is safe to use as a library without the process exiting unexpectedly.

## Saved check format

`checks_save_all()` writes two files per check:

| File | Contents |
|------|----------|
| `checks/{pk}_check.json` | Full check object from the API |
| `checks/{pk}_script.json` | `{"name": "...", "script": "..."}` — the monitoring script |

## Building a standalone binary

```bash
pip install pyinstaller
bash build.sh
```

Output: `dist/uptime-cli`

The build script detects the current OS — on macOS it produces a universal2 (x86_64 + arm64) fat binary; on Linux it builds for the native architecture.

Install to `~/bin`:

```bash
bash install.sh
```
