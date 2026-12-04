"""Configuration for the Resident Advisor Scraper. Everything can be set with an environment
variable; the defaults work out of the box.

    PORT                     port the API listens on (default 8000)
    RESIDENT_ADVISOR_PROXY   optional proxy URL for every request, e.g. http://user:pass@host:port
                             (default: none. Resident Advisor answers your own connection, so no
                             proxy is needed: requests go out from your own connection)
    CACHE                    0 fetches anew on every call (default 1: an answer is kept in memory for
                             a while)

Everything else below is a plain constant with a working default.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

RESIDENT_ADVISOR_PROXY = os.environ.get("RESIDENT_ADVISOR_PROXY") or None


# ---- what the code reads off config: defaults for a direct run ----
CACHE_ENABLED = os.environ.get("CACHE", "1").lower() not in ("0", "false", "no", "off")   # answers kept in memory for a while (cache.py)
MAX_RETRIES = 3
RESIDENT_ADVISOR_EXIT = RESIDENT_ADVISOR_PROXY      # the exit every session leaves through: your proxy, or direct
RETRY_BACKOFF = 2
