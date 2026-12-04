"""URL normalization, domain filtering, and PDF link heuristic utilities."""

from __future__ import annotations

import hashlib
import ipaddress
import posixpath
import re
import socket
from urllib.parse import parse_qsl, unquote, urlencode, urljoin, urlparse, urlunparse

BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "169.254.169.254",
}

BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".arpa")

TRACKING_QUERY_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
}

NON_HTML_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".css",
    ".js",
    ".json",
    ".xml",
    ".zip",
    ".tar",
    ".gz",
    ".mp3",
    ".mp4",
    ".avi",
    ".mov",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".ppt",
    ".pptx",
    ".csv",
}

PDF_CANDIDATE_KEYWORDS = (
    "pdf",
    "download",
    "document",
    "guidance",
    "attachment",
    "sites/default/files",
    "bitstream",
)


def normalize_url(raw_url: str, base_url: str | None = None) -> str | None:
    """Normalize an HTTP/HTTPS URL and strip fragments/tracking parameters.

    Returns None for invalid, empty, or non-HTTP(S) URLs.
    """
    if not raw_url:
        return None

    candidate = raw_url.strip()
    if not candidate or candidate.startswith(("#", "mailto:", "javascript:", "tel:", "data:")):
        return None

    if base_url:
        candidate = urljoin(base_url, candidate)

    parsed = urlparse(candidate)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.netloc:
        return None

    hostname = (parsed.hostname or "").lower()
    if not hostname:
        return None

    port = parsed.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None

    netloc = f"{hostname}:{port}" if port else hostname

    path = parsed.path or "/"
    # Collapse duplicate slashes and resolve dot segments safely
    if path != "/":
        had_trailing_slash = path.endswith("/") and not path.lower().endswith(".pdf/")
        norm_path = posixpath.normpath(path)
        if not norm_path.startswith("/"):
            norm_path = "/" + norm_path
        if had_trailing_slash and norm_path != "/" and "." not in norm_path.rsplit("/", 1)[-1]:
            # Strip trailing slash consistently so /page and /page/ deduplicate
            norm_path = norm_path.rstrip("/") or "/"
    else:
        norm_path = "/"

    # Filter tracking query params while preserving meaningful ordering
    filtered_query = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k.lower() not in TRACKING_QUERY_PARAMS
    ]
    filtered_query.sort(key=lambda item: (item[0], item[1]))
    query = urlencode(filtered_query, doseq=True)

    # Always strip fragments
    return urlunparse((scheme, netloc, norm_path, "", query, ""))


def _canonical_host(netloc: str) -> str:
    host = netloc.split(":", 1)[0].lower()
    if host.startswith("www."):
        return host[4:]
    return host


def is_same_domain(url: str, root_url: str) -> bool:
    """Return True if url belongs to the same domain (allowing www. equivalence)."""
    p_url = urlparse(url)
    p_root = urlparse(root_url)
    if not p_url.netloc or not p_root.netloc:
        return False
    # If ports differ explicitly, treat as different origin
    if (p_url.port or None) != (p_root.port or None):
        return False
    return _canonical_host(p_url.netloc) == _canonical_host(p_root.netloc)


def has_pdf_extension(url: str) -> bool:
    """Return True if URL path explicitly ends with .pdf."""
    path = urlparse(url).path.lower()
    return path.endswith(".pdf")


def has_non_html_asset_extension(url: str) -> bool:
    """Return True if URL path ends with a known non-HTML, non-PDF asset extension."""
    path = urlparse(url).path.lower()
    return any(path.endswith(ext) for ext in NON_HTML_EXTENSIONS)


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_public_http_url(
    raw_url: str,
    *,
    resolve_dns: bool = False,
    allow_private: bool = False,
) -> tuple[bool, str | None, str | None]:
    """Validate that a URL is public HTTP/HTTPS and not targeting localhost/private/reserved IPs.

    What it does: Normalizes raw_url and verifies scheme, hostname, and IP safety.
    Why it is needed: Prevents SSRF attacks against internal or local services.
    Input: raw_url (str), resolve_dns (bool), allow_private (bool, only for local tests).
    Output: Tuple (is_valid, normalized_url, error_message).
    """
    norm = normalize_url(raw_url)
    if not norm:
        return False, None, "Please provide a valid http:// or https:// website URL."

    parsed = urlparse(norm)
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        return False, None, "URL must include a valid hostname."

    if allow_private:
        if hostname in {"169.254.169.254", "metadata.google.internal"}:
            return (
                False,
                None,
                f"URL host '{hostname}' is not permitted (internal metadata destinations are blocked).",
            )
        try:
            ip_lit = ipaddress.ip_address(hostname)
            if ip_lit.is_link_local or ip_lit.is_unspecified:
                return (
                    False,
                    None,
                    f"Target IP address '{hostname}' is not permitted.",
                )
        except ValueError:
            pass
        return True, norm, None

    if hostname in BLOCKED_HOSTNAMES or hostname.endswith(BLOCKED_HOST_SUFFIXES):
        return (
            False,
            None,
            f"URL host '{hostname}' is not permitted (localhost/internal destinations are blocked).",
        )

    try:
        ip_literal = ipaddress.ip_address(hostname)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_disallowed_ip(ip_literal):
            return (
                False,
                None,
                f"Target IP address '{hostname}' is not permitted (private/loopback/reserved IP blocked).",
            )
        return True, norm, None

    if resolve_dns:
        try:
            addr_infos = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
        except OSError:
            # Let HTTP client report connectivity/DNS errors rather than masking them here
            return True, norm, None

        for info in addr_infos:
            ip_str = info[4][0].split("%", 1)[0]
            try:
                resolved_ip = ipaddress.ip_address(ip_str)
                if _is_disallowed_ip(resolved_ip):
                    return (
                        False,
                        None,
                        f"Resolved IP address for '{hostname}' is private/reserved and blocked for security.",
                    )
            except ValueError:
                continue

    return True, norm, None


def is_candidate_pdf_url(
    url: str,
    link_text: str = "",
    link_type: str = "",
    download_attr: str | bool = False,
) -> bool:
    """Identify URLs that explicitly end in .pdf or strongly suggest a PDF/file download."""
    if has_pdf_extension(url):
        return True
    if has_non_html_asset_extension(url):
        return False

    type_lower = (link_type or "").lower()
    if "application/pdf" in type_lower:
        return True
    if isinstance(download_attr, str) and download_attr.lower().endswith(".pdf"):
        return True

    parsed = urlparse(url)
    query_lower = parsed.query.lower()
    path_lower = parsed.path.lower()
    text_lower = link_text.lower()

    if any(token in query_lower for token in ("format=pdf", "type=pdf", "output=pdf", "download=pdf")):
        return True
    if any(kw in path_lower for kw in ("/download", "/sites/default/files/", "/bitstream/", ".pdf")):
        return True
    if (download_attr is True or isinstance(download_attr, str) and download_attr != "") and "pdf" in text_lower:
        return True
    if "pdf" in text_lower and any(kw in path_lower or kw in query_lower for kw in PDF_CANDIDATE_KEYWORDS):
        return True
    return False


def extract_document_name(url: str, content_disposition: str | None = None) -> str:
    """Derive a clean, filesystem-safe PDF document name."""
    filename = ""
    if content_disposition:
        match = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";\r\n]+)"?', content_disposition, re.IGNORECASE)
        if match:
            filename = unquote(match.group(1)).strip()

    if not filename:
        path = unquote(urlparse(url).path)
        filename = posixpath.basename(path.rstrip("/"))

    if not filename:
        short_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()[:10]
        filename = f"document_{short_hash}.pdf"

    filename = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", filename).strip(" .")
    if not filename:
        filename = "document.pdf"
    if not filename.lower().endswith(".pdf"):
        filename = f"{filename}.pdf"
    return filename


def unique_local_filename(pdf_url: str, document_name: str) -> str:
    """Generate a deterministic collision-free filename in downloads/."""
    short_hash = hashlib.sha256(pdf_url.encode("utf-8")).hexdigest()[:8]
    stem = document_name[:-4] if document_name.lower().endswith(".pdf") else document_name
    stem = stem[:80]
    return f"{stem}_{short_hash}.pdf"
