"""Small cached HTTP client that respects SEC fair-access rules."""
import gzip
import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache"
CACHE_TTL = 12 * 3600
_last_request = 0.0


def _user_agent(url):
    if "sec.gov" not in url:
        return "Mozilla/5.0 (compatible; SP100StockScanner/1.0)"
    email = os.environ.get("SEC_CONTACT_EMAIL")
    if not email:
        raise SystemExit("Set SEC_CONTACT_EMAIL (SEC requires a contact address).")
    return f"SP100StockScanner {email}"


def get(url, ttl=CACHE_TTL, retries=4):
    global _last_request
    cached = CACHE_DIR / hashlib.sha1(url.encode()).hexdigest()
    if cached.exists() and time.time() - cached.stat().st_mtime < ttl:
        return cached.read_bytes()
    for attempt in range(retries):
        time.sleep(max(0.0, _last_request + 0.15 - time.time()))
        _last_request = time.time()
        request = urllib.request.Request(
            url, headers={"User-Agent": _user_agent(url), "Accept-Encoding": "gzip"}
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                body = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
            break
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            permanent = getattr(error, "code", None) in (400, 403, 404)
            if permanent or attempt == retries - 1:
                raise
            time.sleep(2 ** (attempt + 1))
    CACHE_DIR.mkdir(exist_ok=True)
    cached.write_bytes(body)
    return body


def get_json(url, **kwargs):
    return json.loads(get(url, **kwargs))
