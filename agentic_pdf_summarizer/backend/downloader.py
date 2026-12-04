"""PDF link validation, HTTPX streaming download, and %PDF- signature verification."""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from backend.config import Settings, get_settings
from backend.database import utc_now_iso
from backend.url_utils import (
    extract_document_name,
    normalize_url,
    unique_local_filename,
    validate_public_http_url,
)

TRANSIENT_DOWNLOAD_CODES = {429, 500, 502, 503, 504}
VALID_PDF_CONTENT_TYPES = {
    "application/pdf",
    "application/x-pdf",
    "application/acrobat",
    "applications/vnd.pdf",
    "text/pdf",
    "text/x-pdf",
    "application/octet-stream",
    "binary/octet-stream",
}


@dataclass
class DownloadOutcome:
    """Outcome of validating and downloading a single PDF URL."""

    pdf_url: str
    final_url: str
    document_name: str
    is_valid_pdf: bool
    download_status: str  # "Success", "Invalid PDF", "Failed"
    local_file_path: str | None = None
    sha256_checksum: str | None = None
    file_size_bytes: int | None = None
    downloaded_at: str | None = None
    download_time_sec: float = 0.0
    http_status: int | None = None
    content_type: str | None = None
    error_message: str | None = None


class PDFDownloader:
    """Validates and downloads PDFs via HTTPX with signature and completeness checks."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.settings.downloads_dir.mkdir(parents=True, exist_ok=True)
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
                "Accept": "application/pdf,application/octet-stream;q=0.9,*/*;q=0.8",
            },
        )

    def _get_safe_response(self, client: httpx.Client, url: str) -> httpx.Response:
        target = url
        for _ in range(6):
            ok, norm_target, err = validate_public_http_url(
                target,
                resolve_dns=self._external_client is None,
                allow_private=self.settings.allow_private_urls,
            )
            if not ok or not norm_target:
                raise httpx.HTTPError(err or f"Blocked unsafe PDF target: {target}")
            response = client.get(norm_target)
            if response.is_redirect and "location" in response.headers:
                next_url = normalize_url(response.headers["location"], base_url=norm_target)
                if not next_url:
                    raise httpx.HTTPError(f"Invalid redirect location from {norm_target}")
                target = next_url
                continue
            final_url = normalize_url(str(response.url))
            if final_url:
                ok_final, _, err_final = validate_public_http_url(
                    final_url,
                    resolve_dns=self._external_client is None,
                    allow_private=self.settings.allow_private_urls,
                )
                if not ok_final:
                    raise httpx.HTTPError(err_final or f"Blocked unsafe redirect destination: {final_url}")
            return response
        raise httpx.TooManyRedirects(f"Exceeded maximum redirects downloading {url}")

    def validate_and_download(
        self,
        pdf_url: str,
        suggested_name: str | None = None,
    ) -> DownloadOutcome:
        """Download pdf_url, verify HTTP status, Content-Type, completeness, and %PDF- signature.

        What it does: Validates URL safety, downloads PDF bytes via HTTPX, and checks %PDF- signature.
        Why it is needed: Ensures HTML error pages or broken files are never treated as valid PDFs.
        Input: pdf_url (str), optional suggested_name (str).
        Output: DownloadOutcome with status, local_file_path, sha256_checksum, or error_message.
        """
        start_ts = time.perf_counter()
        ok_url, norm_url, url_err = validate_public_http_url(
            pdf_url,
            resolve_dns=self._external_client is None,
            allow_private=self.settings.allow_private_urls,
        )
        doc_name = suggested_name or extract_document_name(pdf_url)
        if not ok_url or not norm_url:
            return DownloadOutcome(
                pdf_url=pdf_url,
                final_url=pdf_url,
                document_name=doc_name,
                is_valid_pdf=False,
                download_status="Invalid PDF",
                download_time_sec=round(time.perf_counter() - start_ts, 4),
                error_message=url_err or "Invalid PDF URL format.",
            )

        owns_client = self._external_client is None
        client = self._build_client(norm_url)
        max_retries = self.settings.max_retries

        try:
            last_error: str | None = None
            for attempt in range(max_retries + 1):
                try:
                    response = self._get_safe_response(client, norm_url)
                except (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError) as exc:
                    last_error = f"Network error downloading {norm_url}: {exc}"
                    if attempt < max_retries:
                        time.sleep(0.5 * (attempt + 1))
                        continue
                    return DownloadOutcome(
                        pdf_url=norm_url,
                        final_url=norm_url,
                        document_name=doc_name,
                        is_valid_pdf=False,
                        download_status="Failed",
                        download_time_sec=round(time.perf_counter() - start_ts, 4),
                        error_message=last_error,
                    )
                except httpx.HTTPError as exc:
                    return DownloadOutcome(
                        pdf_url=norm_url,
                        final_url=norm_url,
                        document_name=doc_name,
                        is_valid_pdf=False,
                        download_status="Failed",
                        download_time_sec=round(time.perf_counter() - start_ts, 4),
                        error_message=str(exc),
                    )

                final_url = normalize_url(str(response.url)) or norm_url
                content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()

                if response.status_code in TRANSIENT_DOWNLOAD_CODES and attempt < max_retries:
                    last_error = f"HTTP {response.status_code} while downloading {final_url}"
                    time.sleep(0.5 * (attempt + 1))
                    continue

                if response.status_code >= 400:
                    return DownloadOutcome(
                        pdf_url=norm_url,
                        final_url=final_url,
                        document_name=doc_name,
                        is_valid_pdf=False,
                        download_status="Failed",
                        http_status=response.status_code,
                        content_type=content_type or None,
                        download_time_sec=round(time.perf_counter() - start_ts, 4),
                        error_message=f"HTTP {response.status_code} error while downloading PDF.",
                    )

                raw_bytes = response.content
                # Check Content-Length completeness when uncompressed
                content_length_hdr = response.headers.get("content-length")
                content_encoding = response.headers.get("content-encoding", "").strip()
                if content_length_hdr and not content_encoding:
                    try:
                        expected_len = int(content_length_hdr)
                        if len(raw_bytes) < expected_len:
                            return DownloadOutcome(
                                pdf_url=norm_url,
                                final_url=final_url,
                                document_name=doc_name,
                                is_valid_pdf=False,
                                download_status="Failed",
                                http_status=response.status_code,
                                content_type=content_type or None,
                                download_time_sec=round(time.perf_counter() - start_ts, 4),
                                error_message=(
                                    f"Incomplete download: received {len(raw_bytes)} bytes, "
                                    f"expected {expected_len} bytes."
                                ),
                            )
                    except ValueError:
                        pass

                resolved_name = extract_document_name(
                    final_url, response.headers.get("content-disposition")
                )
                return self._validate_and_store_pdf_bytes(
                    raw_bytes=raw_bytes,
                    norm_url=norm_url,
                    final_url=final_url,
                    resolved_name=resolved_name,
                    http_status=response.status_code,
                    content_type=content_type,
                    start_ts=start_ts,
                )

            return DownloadOutcome(
                pdf_url=norm_url,
                final_url=norm_url,
                document_name=doc_name,
                is_valid_pdf=False,
                download_status="Failed",
                download_time_sec=round(time.perf_counter() - start_ts, 4),
                error_message=last_error or "Download failed after retries.",
            )
        finally:
            if owns_client:
                client.close()

    def _validate_and_store_pdf_bytes(
        self,
        *,
        raw_bytes: bytes,
        norm_url: str,
        final_url: str,
        resolved_name: str,
        http_status: int,
        content_type: str,
        start_ts: float,
    ) -> DownloadOutcome:
        """Validate PDF bytes (%PDF- signature, size, non-HTML) and persist to downloads_dir."""
        if len(raw_bytes) > self.settings.max_pdf_bytes:
            return DownloadOutcome(
                pdf_url=norm_url,
                final_url=final_url,
                document_name=resolved_name,
                is_valid_pdf=False,
                download_status="Failed",
                http_status=http_status,
                content_type=content_type or None,
                download_time_sec=round(time.perf_counter() - start_ts, 4),
                error_message=(
                    f"PDF exceeds configured size limit ({len(raw_bytes)} > {self.settings.max_pdf_bytes} bytes)."
                ),
            )
        if not raw_bytes:
            return DownloadOutcome(
                pdf_url=norm_url,
                final_url=final_url,
                document_name=resolved_name,
                is_valid_pdf=False,
                download_status="Invalid PDF",
                http_status=http_status,
                content_type=content_type or None,
                download_time_sec=round(time.perf_counter() - start_ts, 4),
                error_message="Downloaded response body is empty (0 bytes).",
            )

        # Reject HTML error/challenge pages masquerading as PDFs
        if "html" in content_type or raw_bytes[:15].lstrip().lower().startswith((b"<!doctype", b"<html")):
            return DownloadOutcome(
                pdf_url=norm_url,
                final_url=final_url,
                document_name=resolved_name,
                is_valid_pdf=False,
                download_status="Invalid PDF",
                http_status=http_status,
                content_type=content_type or None,
                download_time_sec=round(time.perf_counter() - start_ts, 4),
                error_message=f"URL returned HTML ({content_type or 'text/html'}) instead of a valid PDF.",
            )

        if content_type and content_type not in VALID_PDF_CONTENT_TYPES and b"%PDF-" not in raw_bytes[:1024]:
            return DownloadOutcome(
                pdf_url=norm_url,
                final_url=final_url,
                document_name=resolved_name,
                is_valid_pdf=False,
                download_status="Invalid PDF",
                http_status=http_status,
                content_type=content_type,
                download_time_sec=round(time.perf_counter() - start_ts, 4),
                error_message=f"Unexpected Content-Type '{content_type}' and missing %PDF- header.",
            )

        if b"%PDF-" not in raw_bytes[:1024]:
            return DownloadOutcome(
                pdf_url=norm_url,
                final_url=final_url,
                document_name=resolved_name,
                is_valid_pdf=False,
                download_status="Invalid PDF",
                http_status=http_status,
                content_type=content_type or None,
                download_time_sec=round(time.perf_counter() - start_ts, 4),
                error_message="Downloaded file failed PDF signature check (missing %PDF- header).",
            )

        local_filename = unique_local_filename(norm_url, resolved_name)
        downloads_root = Path(self.settings.downloads_dir).resolve()
        target_path = (downloads_root / local_filename).resolve()
        if not target_path.is_relative_to(downloads_root):
            raise ValueError(f"Refusing to write outside downloads directory: {target_path}")
        target_path.write_bytes(raw_bytes)

        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        return DownloadOutcome(
            pdf_url=norm_url,
            final_url=final_url,
            document_name=resolved_name,
            is_valid_pdf=True,
            download_status="Success",
            local_file_path=str(target_path),
            sha256_checksum=sha256,
            file_size_bytes=len(raw_bytes),
            downloaded_at=utc_now_iso(),
            download_time_sec=round(time.perf_counter() - start_ts, 4),
            http_status=http_status,
            content_type=content_type or "application/pdf",
        )

