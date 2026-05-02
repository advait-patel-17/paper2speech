import re
from urllib.parse import urlparse

import httpx

_NEW_STYLE = re.compile(r"\d{4}\.\d{4,5}(v\d+)?")
_OLD_STYLE = re.compile(r"[a-z\-]+(\.[A-Z]{2})?/\d{7}(v\d+)?")


def parse_arxiv_url(url: str) -> str:
    if not url or not isinstance(url, str):
        raise ValueError(f"Not a valid arXiv URL: {url!r}")

    candidate = url.strip()
    if not candidate:
        raise ValueError(f"Not a valid arXiv URL: {url!r}")

    if "://" not in candidate:
        candidate = "https://" + candidate

    parsed = urlparse(candidate)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"Not a valid arXiv URL: {url!r}")

    host = parsed.netloc.lower()
    if host not in ("arxiv.org", "www.arxiv.org"):
        raise ValueError(f"Not an arXiv URL: {url!r}")

    path = parsed.path.lstrip("/")
    if path.endswith(".pdf"):
        path = path[:-4]

    for prefix in ("abs/", "pdf/", "html/"):
        if path.startswith(prefix):
            path = path[len(prefix):]
            break
    else:
        raise ValueError(f"Not a valid arXiv URL path: {url!r}")

    if _NEW_STYLE.fullmatch(path) or _OLD_STYLE.fullmatch(path):
        return path

    raise ValueError(f"Could not parse arXiv id from URL: {url!r}")


def fetch_html(arxiv_id: str, *, client: httpx.Client | None = None) -> str:
    arxiv_url = f"https://arxiv.org/html/{arxiv_id}"
    ar5iv_url = f"https://ar5iv.labs.arxiv.org/html/{arxiv_id}"

    def _try(c: httpx.Client) -> str:
        try:
            r = c.get(arxiv_url)
            if r.status_code == 200 and len(r.content) >= 500:
                return r.text
        except httpx.HTTPError:
            pass

        try:
            r = c.get(ar5iv_url)
            if r.status_code == 200 and len(r.content) >= 500:
                return r.text
        except httpx.HTTPError:
            pass

        raise RuntimeError(
            f"Could not fetch HTML for {arxiv_id} from arxiv.org or ar5iv"
        )

    if client is not None:
        return _try(client)

    with httpx.Client(follow_redirects=True, timeout=30.0) as c:
        return _try(c)
