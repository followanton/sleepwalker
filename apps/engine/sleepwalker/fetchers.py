import zlib
from typing import Any, Dict, Optional, Tuple, List
from urllib.request import Request, HTTPRedirectHandler
from urllib.error import URLError, HTTPError
import re
import time

from .helpers import USER_AGENT
from .extractors.normalize import _clean_robots_value
from .url_safety import UnsafeURL, validate_public_http_url
from .http_transport import public_http_opener
from .state_manager import state_manager

# Brotli is optional at runtime; only advertise encodings we can decode.
try:
    import brotli as _brotli_mod  # type: ignore
except Exception:  # pragma: no cover - depends on installed packages
    _brotli_mod = None

def _build_accept_encoding() -> str:
    """Advertise only encodings this process can actually decode."""
    return "gzip, deflate" + (", br" if _brotli_mod is not None else "")


_STATIC_ACCEPT_ENCODING = _build_accept_encoding()

# Static (urllib) fetches read untrusted bodies without a browser's sandbox,
# so bound everything: bytes off the wire, decompressed size, and wall clock.
_MAX_FETCH_BYTES = 8 * 1024 * 1024
_MAX_DECODED_BYTES = 24 * 1024 * 1024
_FETCH_CHUNK_BYTES = 64 * 1024


def _is_fetchable_content_type(ctype: str) -> bool:
    """Static fetches extract text-like documents only; refuse obvious binary."""
    if not ctype:
        return True
    main = ctype.split(";", 1)[0].strip().lower()
    if not main:
        return True
    if main.startswith("text/"):
        return True
    if main in ("application/xhtml+xml", "application/xml", "application/json"):
        return True
    if main.endswith("+xml") or main.endswith("+json"):
        return True
    return False


def _brotli_decompress_capped(raw: bytes, cap: int) -> bytes:
    """Decompress brotli with the decoder's own output bound.

    Slicing the compressed input alone does not bound memory: a sub-1KB bomb
    can expand to gigabytes in a single process() call. output_buffer_limit
    (brotli >= 1.2) makes the decoder emit at most one buffer per call, so
    peak memory stays near the cap. Decoders without that parameter fall back
    to per-slice decoding (input-bounded only).
    """
    decomp = _brotli_mod.Decompressor()
    step = getattr(decomp, "process", None) or getattr(decomp, "decompress", None)
    out = bytearray()
    limited = True
    for i in range(0, len(raw), _FETCH_CHUNK_BYTES):
        data = raw[i : i + _FETCH_CHUNK_BYTES]
        while True:
            try:
                if limited:
                    try:
                        piece = step(data, output_buffer_limit=_FETCH_CHUNK_BYTES)
                    except TypeError:
                        limited = False
                        piece = step(data)
                else:
                    piece = step(data)
            except Exception:
                # Truncated tail (the wire read is capped); keep what decoded.
                return bytes(out[:cap])
            out.extend(piece)
            if len(out) >= cap:
                return bytes(out[:cap])
            if not limited or not piece:
                break
            data = b""  # drain buffered output before feeding more input
    return bytes(out[:cap])


# Bot-challenge detection for static fetches. A static fetch cannot solve a
# challenge, so the best it can do is recognize one with high precision and
# let callers refuse to treat the interstitial as page content. Markers are
# kept deliberately narrow: a false positive here blocks a legitimate result.

# Fire on any HTTP status: these strings only ever appear on challenge
# interstitials. Deliberately not here: cf-turnstile and
# challenges.cloudflare.com (Turnstile widgets are embedded on normal signup
# and login pages) and cdn-cgi/challenge-platform (Cloudflare's JS-detections
# feature injects that script into ordinary 200 responses of protected sites).
_CHALLENGE_HTML_STRONG = (
    ("_cf_chl_opt", "cloudflare"),
    ("geo.captcha-delivery.com", "datadome"),
    ("px-captcha", "perimeterx"),
)

# Fire only when the title matches exactly enough: block pages own these.
_CHALLENGE_TITLES = (
    ("attention required! | cloudflare", "cloudflare"),
    ("access to this page has been denied", "perimeterx"),
)

# Fire only on blocked statuses (401/403/429/503): too generic for a 200.
_CHALLENGE_HTML_BLOCKED_STATUS = (
    ("cdn-cgi/challenge-platform", "cloudflare"),
    ("cf-turnstile", "cloudflare"),
    ("challenges.cloudflare.com", "cloudflare"),
    ("verify you are human", None),
    ("verifying you are human", None),
    ("enable javascript and cookies to continue", None),
    ("checking your browser before accessing", None),
    ("h-captcha", "hcaptcha"),
    ("g-recaptcha", "recaptcha"),
    ("errors.edgesuite.net", "akamai"),
    ("ddos-guard", "ddos-guard"),
)

_BLOCKED_STATUSES = (401, 403, 429, 503)

# Challenge markers live in the head or early body, so detection only looks at
# the start of the page. The title lookup is bounded: the opening tag stops at
# "<" or ">" and the closing tag is searched in a fixed window, so crafted
# input such as "<title<title<title..." stays linear.
_CHALLENGE_SCAN_CHARS = 262144
_TITLE_OPEN_RE = re.compile(r"<title\b[^<>]{0,1024}>")
_TITLE_MAX_CHARS = 4096


def _first_title_lower(html_l: str) -> str:
    match = _TITLE_OPEN_RE.search(html_l)
    if not match:
        return ""
    start = match.end()
    end = html_l.find("</title", start, start + _TITLE_MAX_CHARS)
    if end < 0:
        return ""
    return html_l[start:end].strip()


def detect_static_challenge(
    html: Optional[str],
    status: Optional[int],
    headers: Optional[Dict[str, str]] = None,
) -> Tuple[bool, Optional[str]]:
    """Classify a static fetch result as a bot challenge, with vendor.

    Returns (detected, vendor). High precision over recall: only markers that
    real challenge pages own outright, plus generic captcha markers gated on a
    blocked HTTP status.
    """
    headers_l = {}
    try:
        headers_l = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    except Exception:
        headers_l = {}

    if "challenge" in headers_l.get("cf-mitigated", "").lower():
        return True, "cloudflare"
    waf_action = headers_l.get("x-amzn-waf-action", "").lower()
    if waf_action in ("challenge", "captcha"):
        return True, "aws-waf"

    if not html:
        return False, None
    html_l = html[:_CHALLENGE_SCAN_CHARS].lower()

    for marker, vendor in _CHALLENGE_HTML_STRONG:
        if marker in html_l:
            return True, vendor

    title_l = _first_title_lower(html_l)
    for marker, vendor in _CHALLENGE_TITLES:
        if marker in title_l:
            return True, vendor
    # Cloudflare's interstitial title, but only with a challenge-specific
    # artifact in the page. Bare "cdn-cgi"/"cloudflare" is not enough: every
    # Cloudflare-proxied site carries those (email-decode, rocket-loader), so
    # an article titled "Just a moment..." on such a site is not a challenge.
    if title_l.startswith("just a moment") and (
        "cdn-cgi/challenge-platform" in html_l
        or "_cf_chl" in html_l
        or "turnstile" in html_l
    ):
        return True, "cloudflare"

    if status in _BLOCKED_STATUSES:
        for marker, vendor in _CHALLENGE_HTML_BLOCKED_STATUS:
            if marker in html_l:
                return True, vendor

    return False, None


def _read_body_capped(fp, headers, deadline: float) -> Tuple[bytes, Optional[str]]:
    """Read and decode an HTTP body under byte, decompression and time caps.

    Returns (decoded_bytes, error). Hitting a cap truncates (partial HTML
    still extracts); a body we cannot decode returns an error instead of
    compressed bytes masquerading as text.
    """
    ctype = ""
    enc = ""
    try:
        ctype = headers.get("Content-Type", "") or ""
        enc = (headers.get("Content-Encoding", "") or "").lower().strip()
    except Exception:
        pass
    if not _is_fetchable_content_type(ctype):
        return b"", f"Unsupported content-type for static fetch: {ctype.split(';', 1)[0].strip()}"
    if enc not in ("", "identity", "gzip", "deflate", "br"):
        return b"", f"Unsupported content-encoding: {enc}"
    if enc == "br" and _brotli_mod is None:
        return b"", "Response is brotli-encoded but no brotli decoder is installed"

    raw = bytearray()
    while len(raw) < _MAX_FETCH_BYTES:
        if time.monotonic() > deadline:
            if raw:
                break
            return b"", "Read deadline exceeded before any body bytes arrived"
        chunk = fp.read(min(_FETCH_CHUNK_BYTES, _MAX_FETCH_BYTES - len(raw)))
        if not chunk:
            break
        raw.extend(chunk)
    raw = bytes(raw)

    try:
        if enc in ("", "identity"):
            return raw[:_MAX_DECODED_BYTES], None
        if enc == "gzip":
            # Decode every member of a (possibly multi-member) gzip stream,
            # like gzip.decompress does, while keeping the output cap.
            out = bytearray()
            data = raw
            while data and len(out) < _MAX_DECODED_BYTES:
                d = zlib.decompressobj(16 + zlib.MAX_WBITS)
                out.extend(d.decompress(data, _MAX_DECODED_BYTES - len(out)))
                if not d.eof or d.unused_data == data:
                    break
                data = d.unused_data
            return bytes(out), None
        if enc == "deflate":
            try:
                return zlib.decompressobj().decompress(raw, _MAX_DECODED_BYTES), None
            except zlib.error:
                return zlib.decompressobj(-zlib.MAX_WBITS).decompress(raw, _MAX_DECODED_BYTES), None
        return _brotli_decompress_capped(raw, _MAX_DECODED_BYTES), None
    except Exception as e:
        return b"", f"Failed to decode {enc}-encoded body: {e}"

# Header utilities (none exported)

# Header values come from the fetched server, so the patterns are bounded and
# stop at the delimiters they look for.
_LINK_URL_RE = re.compile(r"<([^<>]{1,2048})>")
_LINK_REL_DOUBLE_RE = re.compile(r";\s*rel\s*=\s*\"([^\"]{1,256})\"", re.IGNORECASE)
_LINK_REL_SINGLE_RE = re.compile(r";\s*rel\s*=\s*'([^']{1,256})'", re.IGNORECASE)


def _parse_link_header_for_canonical(link_value: str) -> Optional[str]:
    if not link_value:
        return None
    parts = [p.strip() for p in link_value.split(",") if p.strip()]
    for part in parts:
        m = _LINK_URL_RE.search(part)
        if not m:
            continue
        url_part = m.group(1).strip()
        mrel = _LINK_REL_DOUBLE_RE.search(part)
        if not mrel:
            mrel = _LINK_REL_SINGLE_RE.search(part)
        if not mrel:
            continue
        rel_tokens = {t.strip().lower() for t in mrel.group(1).split(" ") if t.strip()}
        if "canonical" in rel_tokens:
            return url_part
    return None


def parse_header_signals(
    headers_dict: Dict[str, str],
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    if not headers_dict:
        return None, None, None, None
    link_val = headers_dict.get("link")
    canonical_from_header = (
        _parse_link_header_for_canonical(link_val) if link_val else None
    )
    robots_generic_raw = headers_dict.get("x-robots-tag")
    robots_googlebot_raw = headers_dict.get("x-googlebot")
    robots_generic = _clean_robots_value(robots_generic_raw)
    robots_googlebot = _clean_robots_value(robots_googlebot_raw)
    robots_combined = robots_googlebot or robots_generic
    return canonical_from_header, robots_combined, robots_googlebot, robots_generic


class _RecordingRedirectHandler(HTTPRedirectHandler):
    def __init__(self):
        super().__init__()
        self.chain: List[Dict[str, Any]] = []

    def _record(self, req, code, msg, hdrs):
        try:
            loc = hdrs.get("Location") if hdrs else None
        except Exception:
            loc = None
        try:
            url = (
                getattr(req, "full_url", None)
                or getattr(req, "get_full_url", lambda: None)()
            )
        except Exception:
            url = None
        self.chain.append({"status": int(code), "url": url, "location": loc})

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_public_http_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)

    def http_error_301(self, req, fp, code, msg, headers):
        self._record(req, code, msg, headers)
        return super().http_error_301(req, fp, code, msg, headers)

    def http_error_302(self, req, fp, code, msg, headers):
        self._record(req, code, msg, headers)
        return super().http_error_302(req, fp, code, msg, headers)

    def http_error_303(self, req, fp, code, msg, headers):
        self._record(req, code, msg, headers)
        return super().http_error_303(req, fp, code, msg, headers)

    def http_error_307(self, req, fp, code, msg, headers):
        self._record(req, code, msg, headers)
        return super().http_error_307(req, fp, code, msg, headers)

    def http_error_308(self, req, fp, code, msg, headers):
        self._record(req, code, msg, headers)
        return super().http_error_308(req, fp, code, msg, headers)


# SSR fetchers


def fetch_ssr_html(
    url: str,
    timeout: int = 25,
    profile: str = "static",
    referer: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    """Fetch one public page over HTTP(S) without a browser.

    Returns (html, error, canonical_from_link_header, robots_from_headers).
    Response status, headers and redirects are recorded in the thread-local
    trace (state_manager) for the caller.
    """
    # Clear the thread-local traces before any early return: a reused
    # threadpool thread must never serve another request's status, headers,
    # or redirect chain to this request's consumers (challenge detection,
    # http_status, final_url).
    state_manager.clear_traces()

    try:
        url = validate_public_http_url(url)
    except UnsafeURL as e:
        return None, f"Unsafe URL: {e}", None, None

    if profile == "viewsource":
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
            "Accept-Encoding": _STATIC_ACCEPT_ENCODING,
            "Accept-Language": "en-US,en;q=0.9",
        }
    else:
        headers = {"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}

    req = Request(url, headers=headers)
    if referer:
        req.add_header("Referer", referer)

    body_read_budget = max(int(timeout or 25), 5)
    try:
        handler = _RecordingRedirectHandler()
        opener = public_http_opener(handler)
        with opener.open(req, timeout=timeout) as resp:
            # The body gets its own wall-clock budget, started after connect,
            # TLS, redirects, and headers (those already answer to the
            # per-operation socket timeout).
            raw, body_err = _read_body_capped(
                resp, resp.headers, time.monotonic() + body_read_budget
            )
            headers_lower = {k.lower(): v for k, v in resp.headers.items()}
            h_canonical, h_robots_combined, _, _ = parse_header_signals(headers_lower)
            # Record trace (even when the body is undecodable, so callers
            # still see the real status and response headers)
            try:
                final_url = getattr(resp, "geturl", lambda: None)() or url
                status = getattr(resp, "getcode", lambda: None)()
            except Exception:
                final_url, status = (url, None)
            chain = list(getattr(handler, "chain", []) or [])
            chain.append({"status": status, "url": final_url})

            # Capture headers for HTTP headers extraction
            headers_dict = {}
            if resp and hasattr(resp, "headers"):
                headers_dict = dict(resp.headers)

            state_manager.set_ssr_raw_trace(
                {
                    "final_url": final_url,
                    "status": status,
                    "redirect_chain": chain,
                    "headers": headers_dict,
                }
            )
            if body_err:
                return None, body_err, h_canonical, h_robots_combined
            charset = "utf-8"
            ctype = resp.headers.get("Content-Type", "")
            m = re.search(r"charset=([^;\s]+)", ctype, re.IGNORECASE)
            if m:
                charset = m.group(1)
            try:
                html = raw.decode(charset, errors="replace")
            except LookupError:
                html = raw.decode("utf-8", errors="replace")
            return html, None, h_canonical, h_robots_combined
    except HTTPError as e:
        # Attempt to read body for extraction on 4xx/5xx (same caps as success)
        try:
            raw, body_err = _read_body_capped(
                e, e.headers, time.monotonic() + body_read_budget
            )
        except Exception:
            raw, body_err = b"", None
        if body_err:
            raw = b""
        charset = "utf-8"
        try:
            ctype = e.headers.get("Content-Type", "")
            m = re.search(r"charset=([^;\s]+)", ctype, re.IGNORECASE)
            if m:
                charset = m.group(1)
        except Exception:
            pass
        try:
            html = raw.decode(charset, errors="replace") if raw else None
        except LookupError:
            html = raw.decode("utf-8", errors="replace") if raw else None
        # Record trace (final status is error code)
        # Try to capture headers even from error response
        headers_dict = {}
        if hasattr(e, "headers"):
            try:
                headers_dict = dict(e.headers)
            except Exception:
                pass

        state_manager.set_ssr_raw_trace(
            {
                "final_url": url,
                "status": int(getattr(e, "code", 0) or 0),
                "redirect_chain": (getattr(handler, "chain", []) or []),
                "headers": headers_dict,
            }
        )
        return (
            html,
            f"HTTPError {getattr(e, 'code', '?')}: {getattr(e, 'reason', '')}",
            None,
            None,
        )
    except URLError as e:
        return None, f"URLError: {e.reason}", None, None
    except Exception as e:
        return None, f"Exception: {e}", None, None
