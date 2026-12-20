"""Find and download a datasheet PDF from a part number, using free sources only.

Order: (1) well-known manufacturer URL patterns, (2) a web search (DuckDuckGo HTML, no key).
Every candidate is only accepted after it is VERIFIED: it must really be a PDF (magic bytes),
within the size limit, and its first pages must mention the part number (or a shorter base of it,
so "LM358DR" matches a datasheet titled "LM358"). A wrong datasheet is worse than none, so
anything unverified is rejected and listed in `tried`.

Safety (URLs come from search results, i.e. the internet): only http(s), every hop's host must
resolve to PUBLIC addresses only (no localhost / private / link-local), at most MAX_REDIRECTS
redirects, a hard size cap while streaming, and short timeouts. HTTP and DNS are injectable so the
whole thing is testable offline.
"""

from __future__ import annotations

import ipaddress
import re
import socket
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import parse_qs, quote, unquote, urljoin, urlparse

import httpx

MAX_REDIRECTS = 4
MAX_BYTES = 25 * 1024 * 1024
MAX_SEARCH_RESULTS = 6
MAX_CANDIDATES = 24
PAGES_TO_CHECK = 3
USER_AGENT = "Mozilla/5.0 (compatible; KiCadSymbolAI/1.0; +datasheet-fetch)"

Resolver = Callable[[str], list[str]]


class FetchError(ValueError):
    pass


@dataclass
class Candidate:
    url: str
    source: str  # "ti", "analog", "search", ...


@dataclass
class FetchResult:
    found: bool
    part_number: str
    url: str = ""
    source: str = ""
    pdf: bytes = b""
    pages: int = 0
    matched: str = ""  # the part-number form that was found inside the PDF
    tried: list[str] = field(default_factory=list)  # "url -> reason" for every rejected candidate
    note: str = ""


# ---------------------------------------------------------------- part numbers
_CLEAN = re.compile(r"[^A-Za-z0-9\-_./+]")


def clean_part(part: str) -> str:
    part = _CLEAN.sub("", part.strip())
    if not 2 <= len(part) <= 64:
        raise FetchError("Part number must be 2-64 characters (letters, digits, - _ . / +)")
    return part


def base_forms(part: str) -> list[str]:
    """The part number, then progressively shorter bases (package/reel suffix letters removed):
    LM358DR -> [LM358DR, LM358D, LM358]. Never shorter than 4 chars and always keeps a digit."""
    forms = [part]
    cur = part
    while len(cur) > 4 and cur[-1].isalpha() and len(forms) < 4:
        cur = cur[:-1]
        if any(c.isdigit() for c in cur):
            forms.append(cur)
    return forms


# ---------------------------------------------------------------- candidate sources
def _patterns(part: str) -> list[Candidate]:
    p, lo, up = quote(part), quote(part.lower()), quote(part.upper())
    return [
        Candidate(f"https://www.ti.com/lit/ds/symlink/{lo}.pdf", "ti"),
        Candidate(f"https://www.analog.com/media/en/technical-documentation/data-sheets/{up}.pdf", "analog"),
        Candidate(f"https://www.st.com/resource/en/datasheet/{lo}.pdf", "st"),
        Candidate(f"https://www.nxp.com/docs/en/data-sheet/{up}.pdf", "nxp"),
        Candidate(f"https://www.onsemi.com/pdf/datasheet/{lo}-d.pdf", "onsemi"),
        Candidate(f"https://www.diodes.com/assets/Datasheets/{up}.pdf", "diodes"),
    ]


def parse_search_results(html: str, limit: int = MAX_SEARCH_RESULTS) -> list[str]:
    """Result links from a DuckDuckGo HTML page (they are wrapped as //duckduckgo.com/l/?uddg=<url>)."""
    urls: list[str] = []
    for href in re.findall(r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"', html):
        href = href.replace("&amp;", "&")
        if "uddg=" in href:
            target = parse_qs(urlparse(urljoin("https://duckduckgo.com", href)).query).get("uddg", [""])[0]
            href = unquote(target)
        if urlparse(href).scheme in ("http", "https") and href not in urls:
            urls.append(href)
        if len(urls) >= limit:
            break
    return urls


# ---------------------------------------------------------------- safe HTTP
def default_resolver(host: str) -> list[str]:
    try:
        return sorted({info[4][0] for info in socket.getaddrinfo(host, None)})
    except OSError as exc:
        raise FetchError(f"cannot resolve {host}") from exc


def check_public_url(url: str, resolve: Resolver) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise FetchError("only http/https URLs are allowed")
    if parsed.username or parsed.password:
        raise FetchError("URLs with credentials are not allowed")
    host = parsed.hostname
    try:
        ips = [host] if ipaddress.ip_address(host) else []
    except ValueError:
        ips = resolve(host)
    if not ips:
        raise FetchError(f"cannot resolve {host}")
    for ip in ips:
        addr = ipaddress.ip_address(ip.split("%")[0])
        if not addr.is_global:
            raise FetchError(f"{host} is not a public address")


def safe_get(client: httpx.Client, url: str, resolve: Resolver, max_bytes: int = MAX_BYTES) -> tuple[bytes, str, str]:
    """GET with per-hop public-address checks, capped redirects and a streaming size cap.
    Returns (body, content_type, final_url)."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        check_public_url(current, resolve)
        with client.stream("GET", current, headers={"User-Agent": USER_AGENT}, follow_redirects=False) as resp:
            if resp.status_code in (301, 302, 303, 307, 308):
                location = resp.headers.get("location")
                if not location:
                    raise FetchError("redirect without a location")
                current = urljoin(current, location)
                continue
            if resp.status_code != 200:
                raise FetchError(f"HTTP {resp.status_code}")
            declared = resp.headers.get("content-length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                raise FetchError("file is larger than the size limit")
            body = bytearray()
            for chunk in resp.iter_bytes():
                body.extend(chunk)
                if len(body) > max_bytes:
                    raise FetchError("file is larger than the size limit")
            return bytes(body), resp.headers.get("content-type", ""), current
    raise FetchError("too many redirects")


# ---------------------------------------------------------------- verification
_SEP = r"[\s\-_/.]*"


def _mentions(text: str, form: str) -> bool:
    """Whole-token match, tolerant of separators inside the part number ("LM-358", "LM 358") but NOT of
    extra letters/digits around it: "LM358D" must not match inside "LM358 Dual"."""
    chars = [re.escape(c) for c in form.upper() if c not in " -_/."]
    if len("".join(chars)) < 4:
        return False
    pattern = r"(?<![A-Z0-9])" + _SEP.join(chars) + r"(?![A-Z0-9])"
    return re.search(pattern, text.upper()) is not None


def verify_pdf(pdf: bytes, part: str) -> tuple[int, str]:
    """(page count, matched form). Raises FetchError when it is not a PDF or does not mention the part."""
    if not pdf.startswith(b"%PDF-"):
        raise FetchError("not a PDF")
    import fitz  # PyMuPDF

    try:
        doc = fitz.open(stream=pdf, filetype="pdf")
    except Exception as exc:  # corrupt file
        raise FetchError("unreadable PDF") from exc
    try:
        pages = doc.page_count
        if pages < 1:
            raise FetchError("empty PDF")
        text = " ".join(doc[i].get_text() for i in range(min(PAGES_TO_CHECK, pages)))
    finally:
        doc.close()
    for form in base_forms(part):
        if _mentions(text, form):
            return pages, form
    raise FetchError("the PDF does not mention this part number")


# ---------------------------------------------------------------- orchestration
def fetch_datasheet(
    part: str,
    client: httpx.Client | None = None,
    resolve: Resolver = default_resolver,
    use_search: bool = True,
) -> FetchResult:
    part = clean_part(part)
    own_client = client is None
    client = client or httpx.Client(timeout=httpx.Timeout(10.0, connect=5.0))
    result = FetchResult(found=False, part_number=part)
    try:
        candidates: list[Candidate] = []
        forms = base_forms(part)
        for form in reversed(forms[:3]):  # the base part (shortest) is where datasheets usually live
            candidates += _patterns(form)
        seen: set[str] = set()

        def attempt(c: Candidate) -> bool:
            if c.url in seen or len(seen) >= MAX_CANDIDATES:
                return False
            seen.add(c.url)
            try:
                body, ctype, final = safe_get(client, c.url, resolve)
                pages, matched = verify_pdf(body, part)
            except (FetchError, httpx.HTTPError) as exc:
                result.tried.append(f"{c.url} -> {exc}")
                return False
            result.found, result.url, result.source, result.pdf = True, final, c.source, body
            result.pages, result.matched = pages, matched
            return True

        for c in candidates:
            if attempt(c):
                return result

        if use_search:
            query = f"{part} datasheet filetype:pdf"
            try:
                html, _, _ = safe_get(client, f"https://html.duckduckgo.com/html/?q={quote(query)}", resolve, max_bytes=2 * 1024 * 1024)
                for url in parse_search_results(html.decode("utf-8", "replace")):
                    if attempt(Candidate(url, "search")):
                        return result
            except (FetchError, httpx.HTTPError) as exc:
                result.tried.append(f"web search -> {exc}")

        result.note = "No verified datasheet found. Upload the PDF yourself."
        return result
    finally:
        if own_client:
            client.close()
