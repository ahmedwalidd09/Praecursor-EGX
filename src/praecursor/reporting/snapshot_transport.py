"""Restrict GitHub release requests to their published asset hosts with bounded retries."""
from http.client import HTTPException
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener, urlopen

RETRY_CODES = frozenset({429, 500, 502, 503, 504})


class GitHubAssetRedirect(HTTPRedirectHandler):
    def __init__(self, asset_url):
        self.asset_url = asset_url

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        new = urlsplit(newurl)
        if (req.full_url != self.asset_url or new.scheme != "https"
                or new.netloc != "release-assets.githubusercontent.com"
                or new.username or new.password):
            raise ValueError("Unexpected GitHub asset redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_with_retry(request, *, opener=None, timeout=12, retries=2, backoff=0.5, sleeper=sleep):
    """Open a bounded HTTP request with short exponential backoff on transient failures."""
    open_fn = opener.open if opener is not None else urlopen
    for attempt in range(retries + 1):
        try:
            return open_fn(request, timeout=timeout)
        except HTTPError as exc:
            if exc.code not in RETRY_CODES or attempt >= retries:
                raise
        except (URLError, TimeoutError, HTTPException, OSError):
            if attempt >= retries:
                raise
        sleeper(backoff * (2 ** attempt))
