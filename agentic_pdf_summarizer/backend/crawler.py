"""Breadth-First Search (BFS) website crawler and PDF link discovery module."""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup

from backend.config import Settings, get_settings
from backend.url_utils import (
    extract_document_name,
    has_non_html_asset_extension,
    has_pdf_extension,
    is_candidate_pdf_url,
    is_same_domain,
    normalize_url,
    validate_public_http_url,
)

logger = logging.getLogger(__name__)

TRANSIENT_STATUS_CODES = {429, 500, 502, 503, 504}

@dataclass
class DiscoveredPDF:
    """Represents a PDF link discovered during BFS crawling."""

    pdf_url: str
    document_name: str
    source_page_url: str
    discovery_method: str  # "extension", "content_type_probe", "direct_url"
    content_type: str | None = None
    http_status: int | None = None
    redirected_from: str | None = None


@dataclass
class CrawlError:
    """Represents an error or block encountered while crawling a page or probing a link."""

    url: str
    error_type: str
    message: str
    status_code: int | None = None


@dataclass
class CrawlResult:
    """Structured output of a BFS website crawl."""

    website_url: str
    normalized_start_url: str
    crawled_pages: list[str] = field(default_factory=list)
    blocked_pages: list[str] = field(default_factory=list)
    discovered_pdfs: list[DiscoveredPDF] = field(default_factory=list)
    candidate_links_checked: int = 0
    errors: list[CrawlError] = field(default_factory=list)
    blocked_by_protection: bool = False
    crawl_time_sec: float = 0.0


def is_cloudflare_challenge_html(title: str, html: str, cf_mitigated: str = "", server: str = "") -> bool:
    """Detect whether an HTML page or HTTP response is a Cloudflare / anti-bot challenge.

    What it does: Inspects response headers, page title, and HTML body prefix for challenge markers.
    Why it is needed: Ensures DocSum stops honestly and records BLOCKED_403 instead of parsing a challenge page.
    Input: title (str), html (str), cf_mitigated header (str), server header (str).
    Output: True if a Cloudflare/anti-bot challenge is detected, otherwise False.
    """
    title_l = (title or "").lower()
    html_head = (html or "")[:2500].lower()
    cf_l = (cf_mitigated or "").lower()
    server_l = (server or "").lower()

    if "challenge" in cf_l:
        return True
    if "challenges.cloudflare.com" in html_head or "cf-challenge" in html_head or "__cf_chl_" in html_head:
        return True
    if "just a moment" in title_l or ("cloudflare" in server_l and "just a moment" in html_head):
        return True
    if "<title>just a moment" in html_head:
        return True
    return False


def detect_bot_protection(response: httpx.Response) -> str | None:
    """Detect Cloudflare or HTTP 403 access denial on an HTTPX response.

    What it does: Checks HTTP status 403 and Cloudflare headers/HTML markers.
    Why it is needed: Distinguishes anti-bot protection blocks from empty crawls.
    Input: httpx.Response object.
    Output: Descriptive block message string, or None if not blocked.
    """
    if response.status_code != 403:
        return None
    cf_mitigated = response.headers.get("cf-mitigated", "")
    server = response.headers.get("server", "")
    body_head = ""
    try:
        body_head = response.text[:2500]
    except Exception:
        pass

    if is_cloudflare_challenge_html("", body_head, cf_mitigated=cf_mitigated, server=server):
        return (
            "Blocked by Cloudflare anti-bot challenge (HTTP 403, cf-mitigated: challenge). "
            "Automated crawling cannot bypass bot protection."
        )
    return f"Access denied by target server (HTTP 403 Forbidden) at {response.url}."


def extract_links_from_html(
    html: str,
    page_url: str,
    root_url: str,
) -> tuple[list[dict[str, str]], list[str]]:
    """Separate PDF candidate links from eligible same-domain HTML traversal links.

    What it does: Parses <a>, <iframe>, <embed>, and <object> elements with BeautifulSoup.
    Why it is needed: Discovers both candidate PDF links and internal pages for BFS traversal.
    Input: html (str), page_url (str), root_url (str).
    Output: Tuple (pdf_candidates list of dicts, internal_pages list of normalized URLs).
    """
    soup = BeautifulSoup(html, "lxml")
    pdf_candidates: list[dict[str, str]] = []
    internal_pages: list[str] = []
    seen_candidates: set[str] = set()
    seen_pages: set[str] = set()

    raw_items: list[tuple[str, str, str, str | bool]] = []
    for tag in soup.find_all("a", href=True):
        dl_val: str | bool = tag.get("download", False)
        if tag.has_attr("download") and dl_val == "":
            dl_val = True
        raw_items.append(
            (
                tag.get("href", ""),
                tag.get_text(" ", strip=True),
                tag.get("type", ""),
                dl_val,
            )
        )
    for tag in soup.find_all(["iframe", "embed"], src=True):
        raw_items.append((tag.get("src", ""), tag.get("title", ""), tag.get("type", ""), False))
    for tag in soup.find_all("object", data=True):
        raw_items.append((tag.get("data", ""), tag.get("title", ""), tag.get("type", ""), False))

    for raw_href, anchor_text, link_type, download_attr in raw_items:
        norm = normalize_url(raw_href, base_url=page_url)
        if not norm:
            continue

        # Enforce same-domain restriction for both HTML traversal and candidate PDF links
        if not is_same_domain(norm, root_url):
            continue

        if is_candidate_pdf_url(norm, anchor_text, link_type=link_type, download_attr=download_attr):
            if norm not in seen_candidates:
                seen_candidates.add(norm)
                pdf_candidates.append(
                    {
                        "url": norm,
                        "text": anchor_text,
                        "source_page_url": page_url,
                    }
                )
            continue

        if not has_non_html_asset_extension(norm):
            if norm not in seen_pages:
                seen_pages.add(norm)
                internal_pages.append(norm)

    return pdf_candidates, internal_pages


class BFSCrawler:
    """Breadth-First Search website crawler for HTML traversal and PDF link discovery."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._external_client = client

    def _build_client(self, target_url: str | None = None) -> httpx.Client:
        if self._external_client is not None:
            return self._external_client
        host = (urlsplit(target_url).hostname or "").lower() if target_url else ""
        use_env = host not in {"127.0.0.1", "localhost", "::1"}
        return httpx.Client(
            timeout=self.settings.request_timeout_seconds,
            follow_redirects=False,
            trust_env=use_env,
            headers={
                "User-Agent": self.settings.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )

    def _validate_redirect_target(self, target_url: str, root_url: str) -> str:
        ok, norm_target, err = validate_public_http_url(
            target_url,
            resolve_dns=self._external_client is None,
            allow_private=self.settings.allow_private_urls,
        )
        if not ok or not norm_target:
            raise httpx.HTTPError(err or f"Blocked unsafe redirect target: {target_url}")
        if not is_same_domain(norm_target, root_url):
            raise httpx.HTTPError(
                f"Blocked off-domain redirect from {root_url} to {norm_target}."
            )
        return norm_target

    def _request_with_retries(
        self,
        client: httpx.Client,
        method: str,
        url: str,
        max_retries: int,
        root_url: str | None = None,
    ) -> httpx.Response:
        last_exc: Exception | None = None
        current_target = url
        for attempt in range(max_retries + 1):
            try:
                target = current_target
                for _ in range(6):
                    response = client.request(method, target)
                    if response.is_redirect and "location" in response.headers:
                        next_url = normalize_url(response.headers["location"], base_url=target)
                        if not next_url:
                            raise httpx.HTTPError(f"Invalid redirect location from {target}")
                        if root_url:
                            next_url = self._validate_redirect_target(next_url, root_url)
                        target = next_url
                        continue
                    if root_url:
                        final_url = normalize_url(str(response.url))
                        if final_url and not is_same_domain(final_url, root_url):
                            raise httpx.HTTPError(
                                f"Blocked off-domain redirect to {final_url}."
                            )
                    if response.status_code in TRANSIENT_STATUS_CODES and attempt < max_retries:
                        time.sleep(0.5 * (attempt + 1))
                        break
                    return response
                else:
                    raise httpx.TooManyRedirects(f"Exceeded maximum redirects for {url}")
            except (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError) as exc:
                last_exc = exc
                if attempt < max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise
        if last_exc:
            raise last_exc
        raise RuntimeError(f"Failed request to {url}")

    def _check_sitemap_fallback(
        self,
        client: httpx.Client,
        root_url: str,
        max_urls: int = 25,
    ) -> tuple[list[str], list[CrawlError]]:
        """Check robots.txt and /sitemap.xml for accessible official page/PDF listings when HTTP 403 occurs.

        What it does: Queries robots.txt (for Sitemap directives) and /sitemap.xml on the target domain.
        Why it is needed: Provides a permitted fallback when the target webpage returns HTTP 403.
        Input: client (httpx.Client), root_url (str), max_urls (int).
        Output: Tuple (list of discovered same-domain URLs, list of CrawlError notices).
        """
        from urllib.parse import urlparse

        parsed = urlparse(root_url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        sitemap_urls: list[str] = []
        discovered_urls: list[str] = []
        errors: list[CrawlError] = []

        robots_url = f"{origin}/robots.txt"
        try:
            robots_resp = self._request_with_retries(client, "GET", robots_url, max_retries=0, root_url=root_url)
            if robots_resp.status_code == 200:
                for line in robots_resp.text.splitlines():
                    if line.lower().startswith("sitemap:"):
                        sm_url = normalize_url(line.split(":", 1)[1].strip(), base_url=origin)
                        if sm_url and is_same_domain(sm_url, root_url) and sm_url not in sitemap_urls:
                            sitemap_urls.append(sm_url)
            elif robots_resp.status_code == 403:
                errors.append(
                    CrawlError(
                        url=robots_url,
                        error_type="sitemap_blocked_403",
                        message=f"Fallback robots.txt check also returned HTTP 403 at {robots_url}.",
                        status_code=403,
                    )
                )
        except httpx.HTTPError as exc:
            errors.append(
                CrawlError(
                    url=robots_url,
                    error_type="sitemap_probe_error",
                    message=f"Could not read robots.txt fallback: {exc}",
                )
            )

        default_sitemap = f"{origin}/sitemap.xml"
        if default_sitemap not in sitemap_urls:
            sitemap_urls.append(default_sitemap)

        for sm_url in sitemap_urls[:3]:
            try:
                sm_resp = self._request_with_retries(client, "GET", sm_url, max_retries=0, root_url=root_url)
                if sm_resp.status_code == 403:
                    errors.append(
                        CrawlError(
                            url=sm_url,
                            error_type="sitemap_blocked_403",
                            message=f"Official sitemap fallback returned HTTP 403 at {sm_url}.",
                            status_code=403,
                        )
                    )
                    continue
                if sm_resp.status_code != 200:
                    continue
                soup = BeautifulSoup(sm_resp.text, "lxml")
                for loc in soup.find_all("loc"):
                    candidate = normalize_url(loc.get_text(strip=True), base_url=origin)
                    if candidate and is_same_domain(candidate, root_url) and candidate not in discovered_urls:
                        discovered_urls.append(candidate)
                        if len(discovered_urls) >= max_urls:
                            return discovered_urls, errors
            except httpx.HTTPError:
                continue

        return discovered_urls, errors

    def _probe_candidate_link(
        self,
        client: httpx.Client,
        candidate_url: str,
        source_page_url: str,
        max_retries: int,
        root_url: str,
    ) -> tuple[DiscoveredPDF | None, CrawlError | None]:
        """Verify whether a candidate URL resolves to a PDF (handling redirects and Content-Type)."""
        if has_pdf_extension(candidate_url):
            # Still perform a lightweight HEAD check if possible; if HEAD blocked/405/501, keep candidate for downloader validation
            try:
                resp = self._request_with_retries(
                    client, "HEAD", candidate_url, max_retries=1, root_url=root_url
                )
                final_url = normalize_url(str(resp.url)) or candidate_url
                content_type = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                if resp.status_code in {405, 501}:
                    return (
                        DiscoveredPDF(
                            pdf_url=candidate_url,
                            document_name=extract_document_name(candidate_url),
                            source_page_url=source_page_url,
                            discovery_method="extension",
                            content_type=None,
                            http_status=None,
                        ),
                        None,
                    )
                if resp.status_code >= 400:
                    return (
                        DiscoveredPDF(
                            pdf_url=final_url,
                            document_name=extract_document_name(final_url),
                            source_page_url=source_page_url,
                            discovery_method="extension",
                            content_type=content_type or None,
                            http_status=resp.status_code,
                            redirected_from=candidate_url if final_url != candidate_url else None,
                        ),
                        None,
                    )
                return (
                    DiscoveredPDF(
                        pdf_url=final_url,
                        document_name=extract_document_name(
                            final_url, resp.headers.get("content-disposition")
                        ),
                        source_page_url=source_page_url,
                        discovery_method="extension",
                        content_type=content_type or None,
                        http_status=resp.status_code,
                        redirected_from=candidate_url if final_url != candidate_url else None,
                    ),
                    None,
                )
            except httpx.HTTPError as exc:
                if "Blocked off-domain redirect" in str(exc) or "not permitted" in str(exc):
                    return None, CrawlError(
                        url=candidate_url,
                        error_type="blocked_redirect",
                        message=str(exc),
                    )
                return (
                    DiscoveredPDF(
                        pdf_url=candidate_url,
                        document_name=extract_document_name(candidate_url),
                        source_page_url=source_page_url,
                        discovery_method="extension",
                    ),
                    None,
                )

        # Non-.pdf candidate link: probe headers/signature to check if it serves a PDF
        try:
            resp = self._request_with_retries(
                client, "HEAD", candidate_url, max_retries=max_retries, root_url=root_url
            )
            if resp.status_code in {405, 501}:
                target = candidate_url
                for _ in range(6):
                    with client.stream("GET", target) as stream_resp:
                        if stream_resp.is_redirect and "location" in stream_resp.headers:
                            next_url = normalize_url(stream_resp.headers["location"], base_url=target)
                            if not next_url:
                                break
                            target = self._validate_redirect_target(next_url, root_url)
                            continue
                        final_url = normalize_url(str(stream_resp.url)) or target
                        self._validate_redirect_target(final_url, root_url)
                        content_type = stream_resp.headers.get("content-type", "").split(";")[0].strip().lower()
                        first_chunk = b""
                        for chunk in stream_resp.iter_bytes(chunk_size=1024):
                            first_chunk = chunk[:1024]
                            break
                        if (
                            "application/pdf" in content_type
                            or final_url.lower().endswith(".pdf")
                            or b"%PDF-" in first_chunk
                        ):
                            return (
                                DiscoveredPDF(
                                    pdf_url=final_url,
                                    document_name=extract_document_name(
                                        final_url, stream_resp.headers.get("content-disposition")
                                    ),
                                    source_page_url=source_page_url,
                                    discovery_method="content_type_probe",
                                    content_type=content_type or "application/pdf",
                                    http_status=stream_resp.status_code,
                                    redirected_from=candidate_url if final_url != candidate_url else None,
                                ),
                                None,
                            )
                        break
                return None, None

            final_url = normalize_url(str(resp.url)) or candidate_url
            content_type = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            if "application/pdf" in content_type or final_url.lower().endswith(".pdf"):
                return (
                    DiscoveredPDF(
                        pdf_url=final_url,
                        document_name=extract_document_name(
                            final_url, resp.headers.get("content-disposition")
                        ),
                        source_page_url=source_page_url,
                        discovery_method="content_type_probe",
                        content_type=content_type or None,
                        http_status=resp.status_code,
                        redirected_from=candidate_url if final_url != candidate_url else None,
                    ),
                    None,
                )
            return None, None
        except httpx.HTTPError as exc:
            return None, CrawlError(
                url=candidate_url,
                error_type="probe_error",
                message=f"Failed probing candidate link {candidate_url}: {exc}",
            )

    @staticmethod
    def _score_internal_link(url: str) -> int:
        """Score internal links so dynamic BFS prioritizes technical/resource/PDF-rich pages."""
        lower = url.lower()
        score = 0
        positive = (
            "guidance",
            "resource",
            "technical",
            "document",
            "publication",
            "report",
            "ogmp",
            "methane",
            "manual",
            "download",
            "pdf",
            "sites/default/files",
        )
        negative = (
            "login",
            "signup",
            "register",
            "search",
            "/tag/",
            "/author/",
            "privacy",
            "cookie",
            "terms",
            "contact",
            "about",
        )
        for token in positive:
            if token in lower:
                score += 3
        for token in negative:
            if token in lower:
                score -= 4
        return score

    def crawl(
        self,
        website_url: str,
        *,
        max_depth: int | None = None,
        max_pages: int | None = None,
        dynamic_bfs: bool = True,
    ) -> CrawlResult:
        """Perform Breadth-First Search (BFS) crawling starting at website_url and discover PDF links.

        What it does: Traverses same-domain HTML pages level by level using a FIFO queue, extracting PDF links.
        Why it is needed: Discovers PDFs dynamically across the target site while preventing infinite loops.
        Input: website_url (str), optional max_depth (int), optional max_pages (int).
        Output: CrawlResult containing crawled_pages, blocked_pages, discovered_pdfs, errors, and timing.
        """
        start_ts = time.perf_counter()
        ok, norm_start, err_msg = validate_public_http_url(
            website_url,
            resolve_dns=self._external_client is None,
            allow_private=self.settings.allow_private_urls,
        )
        if not ok or not norm_start:
            raise ValueError(err_msg or f"Invalid website URL: '{website_url}'. Must be a valid public http:// or https:// URL.")

        effective_max_depth = self.settings.default_max_depth if max_depth is None else max_depth
        effective_max_pages = self.settings.default_max_pages if max_pages is None else max_pages

        result = CrawlResult(
            website_url=website_url,
            normalized_start_url=norm_start,
        )

        # BFS Step 1: Initialize FIFO queue with (start_url, depth=0) and visited set for deduplication.
        queue: deque[tuple[str, int]] = deque([(norm_start, 0)])
        queued_or_visited: set[str] = {norm_start}
        discovered_pdf_map: dict[str, DiscoveredPDF] = {}
        sitemap_checked = False

        owns_client = self._external_client is None
        client = self._build_client(norm_start)
        try:
            # BFS Step 2: Process pages level by level until queue is empty or max_pages limit is reached.
            while queue and len(result.crawled_pages) < effective_max_pages:
                current_url, depth = queue.popleft()

                # Respectful crawl delay between consecutive page requests
                if (len(result.crawled_pages) + len(result.blocked_pages)) > 0 and self.settings.crawl_delay_seconds > 0:
                    time.sleep(self.settings.crawl_delay_seconds)

                html_content: str | None = None
                content_type = ""
                final_page_url = current_url
                http_status_code = 200
                response: httpx.Response | None = None

                # BFS Step 3: Fetch page primarily with HTTPX
                try:
                    response = self._request_with_retries(
                        client,
                        "GET",
                        current_url,
                        max_retries=self.settings.max_retries,
                        root_url=norm_start,
                    )
                    final_page_url = normalize_url(str(response.url)) or current_url
                    queued_or_visited.add(final_page_url)
                    http_status_code = response.status_code
                except httpx.HTTPError as exc:
                    result.errors.append(
                        CrawlError(
                            url=current_url,
                            error_type="network_error",
                            message=f"Request failed for {current_url}: {exc}",
                        )
                    )
                    continue

                # BFS Step 4: Report access blocks and inspect an accessible sitemap once.
                protection_msg = detect_bot_protection(response)
                if protection_msg:
                    result.errors.append(
                        CrawlError(
                            url=final_page_url,
                            error_type="http_403",
                            message=protection_msg,
                            status_code=403,
                        )
                    )

                    # Check official sitemap / robots.txt once per domain.
                    if not sitemap_checked:
                        sitemap_checked = True
                        sm_urls, sm_errors = self._check_sitemap_fallback(
                            client, norm_start, max_urls=effective_max_pages
                        )
                        result.errors.extend(sm_errors)
                        for sm_item in sm_urls:
                            if has_pdf_extension(sm_item) and sm_item not in discovered_pdf_map:
                                discovered_pdf_map[sm_item] = DiscoveredPDF(
                                    pdf_url=sm_item,
                                    document_name=extract_document_name(sm_item),
                                    source_page_url=f"{norm_start} (sitemap)",
                                    discovery_method="sitemap",
                                )
                            elif sm_item not in queued_or_visited and depth < effective_max_depth:
                                queued_or_visited.add(sm_item)
                                queue.append((sm_item, depth + 1))

                    result.blocked_by_protection = True
                    result.blocked_pages.append(final_page_url)
                    result.errors.append(
                        CrawlError(
                            url=final_page_url,
                            error_type="BLOCKED_403",
                            message=(
                                "BLOCKED_403: The target returned HTTP 403. "
                                "No browser automation fallback is configured."
                            ),
                            status_code=403,
                        )
                    )
                    continue

                if html_content is None:
                    if response.status_code >= 400:
                        result.errors.append(
                            CrawlError(
                                url=final_page_url,
                                error_type="http_error",
                                message=f"HTTP {response.status_code} returned while fetching {final_page_url}",
                                status_code=response.status_code,
                            )
                        )
                        continue

                    content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
                    # Check if the submitted/visited URL itself serves a PDF directly
                    if "application/pdf" in content_type or response.content[:5] == b"%PDF-":
                        result.crawled_pages.append(final_page_url)
                        if final_page_url not in discovered_pdf_map:
                            discovered_pdf_map[final_page_url] = DiscoveredPDF(
                                pdf_url=final_page_url,
                                document_name=extract_document_name(
                                    final_page_url, response.headers.get("content-disposition")
                                ),
                                source_page_url=final_page_url,
                                discovery_method="direct_url",
                                content_type=content_type or "application/pdf",
                                http_status=http_status_code,
                            )
                        continue

                    if "html" not in content_type and content_type != "":
                        continue
                    html_content = response.text

                # Successfully retrieved HTML page
                result.crawled_pages.append(final_page_url)

                # BFS Step 5: Parse HTML with BeautifulSoup to separate PDF links from internal HTML pages
                pdf_candidates, internal_pages = extract_links_from_html(
                    html_content, final_page_url, norm_start
                )

                for cand in pdf_candidates:
                    result.candidate_links_checked += 1
                    cand_url = cand["url"]
                    if cand_url in discovered_pdf_map:
                        continue
                    discovered, probe_err = self._probe_candidate_link(
                        client,
                        cand_url,
                        cand["source_page_url"],
                        max_retries=1,
                        root_url=norm_start,
                    )
                    if probe_err:
                        result.errors.append(probe_err)
                    if discovered and discovered.pdf_url not in discovered_pdf_map:
                        discovered_pdf_map[discovered.pdf_url] = discovered

                # Dynamic BFS: adapt page/depth budgets when a hub has many high-priority links or 0 PDFs found yet
                pages_to_enqueue = list(internal_pages)
                if dynamic_bfs:
                    pages_to_enqueue.sort(key=self._score_internal_link, reverse=True)
                    if depth == 0:
                        high_priority = [u for u in pages_to_enqueue if self._score_internal_link(u) > 0]
                        if len(high_priority) >= effective_max_pages:
                            effective_max_pages = min(50, max(effective_max_pages, len(high_priority) + 2))
                    if (
                        depth == effective_max_depth
                        and len(discovered_pdf_map) == 0
                        and effective_max_depth < 3
                        and pages_to_enqueue
                    ):
                        effective_max_depth += 1

                # BFS Step 6: Enqueue unseen same-domain pages at depth + 1 if within max_depth
                if depth < effective_max_depth:
                    for next_page in pages_to_enqueue:
                        if next_page not in queued_or_visited:
                            queued_or_visited.add(next_page)
                            queue.append((next_page, depth + 1))

            result.discovered_pdfs = list(discovered_pdf_map.values())
        finally:
            if owns_client:
                client.close()
            result.crawl_time_sec = round(time.perf_counter() - start_ts, 4)

        logger.info(
            "BFS crawl finished for %s: pages=%d, blocked=%d, pdfs=%d, errors=%d, time=%.2fs",
            norm_start,
            len(result.crawled_pages),
            len(result.blocked_pages),
            len(result.discovered_pdfs),
            len(result.errors),
            result.crawl_time_sec,
        )
        return result
