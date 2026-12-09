r"""Local CCAC Oil and Gas Methane Partnership (OGMP) website generator and optional port-9000 server.

Creates the exact CCAC Technical Guidance Documents page structure under ./ccac_mirror:
  - /content/oil-and-gas-methane-partnership-technical-guidance-documents
      Main CCAC page linking to the 10 exact /resources/<slug> subpages.
  - /resources/<slug>
      Individual CCAC resource subpages, each linking to its real PDF under
      /sites/default/files/resources/<filename>.pdf.
  - /sites/default/files/resources/<filename>.pdf
      The 10 CCAC OGMP Technical Guidance PDFs.

Usage:
    .\.venv\Scripts\python.exe scripts\serve_local_ccac_mirror.py
"""

from __future__ import annotations

import html
import http.server
import shutil
import socketserver
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MIRROR_ROOT = PROJECT_ROOT / "ccac_mirror"
CONTENT_DIR = MIRROR_ROOT / "content"
RESOURCES_HTML_DIR = MIRROR_ROOT / "resources"
RESOURCES_PDF_DIR = MIRROR_ROOT / "sites" / "default" / "files" / "resources"

MAIN_CCAC_PATH = "/content/oil-and-gas-methane-partnership-technical-guidance-documents"
MAIN_CCAC_HTML_FILE = CONTENT_DIR / "oil-and-gas-methane-partnership-technical-guidance-documents.html"
PART1_CCAC_PATH = "/content/oil-and-gas-methane-partnership-technical-guidance-documents-part1"
PART1_CCAC_HTML_FILE = CONTENT_DIR / "oil-and-gas-methane-partnership-technical-guidance-documents-part1.html"
PART2_CCAC_PATH = "/content/oil-and-gas-methane-partnership-technical-guidance-documents-part2"
PART2_CCAC_HTML_FILE = CONTENT_DIR / "oil-and-gas-methane-partnership-technical-guidance-documents-part2.html"


@dataclass(frozen=True)
class CCACGuidanceItem:
    code: str
    title: str
    slug: str
    href_slug: str
    pdf_filename: str
    description: str


CCAC_GUIDANCE_ITEMS: tuple[CCACGuidanceItem, ...] = (
    CCACGuidanceItem(
        code="TGD1",
        title="Technical Guidance Document Number 1: Natural Gas-Driven Pneumatic Controllers and Pumps",
        slug="technical-guidance-document-number-1-natural-gas-driven-pneumatic-controllers-and-pumps",
        href_slug="technical-guidance-document-number-1-natural-gas-driven-pneumatic-controllers-and-pumps",
        pdf_filename="2017_OGMP-TGD1-Pneumatic-controls-and-pumps_CCAC.pdf",
        description=(
            "Suggested methodologies for quantifying methane emissions from natural gas-driven pneumatic "
            "controllers and chemical injection/diaphragm pumps, and established mitigation options "
            "including instrument air, electric actuators, and low-bleed replacements."
        ),
    ),
    CCACGuidanceItem(
        code="TGD2",
        title="Technical Guidance Document Number 2: Fugitive Component and Equipment Leaks",
        slug="technical-guidance-document-number-2-fugitive-component-and-equipment-leaks",
        href_slug="technical-guidance-document-number-2-fugitive-component-and-equipment-leaks",
        pdf_filename="2017_OGMP-TGD2-Fugitives_CCAC.pdf",
        description=(
            "Guidance for identifying, quantifying, and mitigating fugitive methane leaks from valves, "
            "flanges, connectors, open-ended lines, and pressure relief devices using emission factors, "
            "Optical Gas Imaging (OGI), Method 21, and Leak Detection and Repair (LDAR) programs."
        ),
    ),
    CCACGuidanceItem(
        code="TGD3",
        title="Technical Guidance Document Number 3: Centrifugal Compressors with \u201cWet\u201d (Oil) Seals",
        slug="technical-guidance-document-number-3-centrifugal-compressors-\u201cwet\u201d-oil-seals",
        href_slug="technical-guidance-document-number-3-centrifugal-compressors-%E2%80%9Cwet%E2%80%9D-oil-seals",
        pdf_filename="2017_OGMP-TGD3-Centrifugal-Compressors_CCAC.pdf",
        description=(
            "Quantification and mitigation methodologies for methane venting from wet-seal degassing drums "
            "in centrifugal compressors, including seal oil gas routing to fuel/flare/vapor recovery and "
            "dry-seal retrofits."
        ),
    ),
    CCACGuidanceItem(
        code="TGD4",
        title="Technical Guidance Document Number 4: Reciprocating Compressors Rod Seal/Packing Vents",
        slug="technical-guidance-document-number-4-reciprocating-compressors-rod-sealpacking-vents",
        href_slug="technical-guidance-document-number-4-reciprocating-compressors-rod-sealpacking-vents",
        pdf_filename="2017_OGMP-TGD4-Reciprocating-Compressors_CCAC.pdf",
        description=(
            "Quantification methodologies (direct flow measurement and Tier-2 engineering estimates) and "
            "mitigation options for methane emissions from reciprocating compressor rod packing and distance "
            "piece vents."
        ),
    ),
    CCACGuidanceItem(
        code="TGD5",
        title="Technical Guidance Document Number 5: Glycol Dehydrators",
        slug="technical-guidance-document-number-5-glycol-dehydrators",
        href_slug="technical-guidance-document-number-5-glycol-dehydrators",
        pdf_filename="2017_OGMP-TGD5-Glycol-Dehydrators_CCAC.pdf",
        description=(
            "Guidance on quantifying and mitigating methane emissions from triethylene glycol (TEG) "
            "dehydration still-column and flash tank vents via flash tank separators, vapor recovery, "
            "glycol circulation optimization, and electric pumps."
        ),
    ),
    CCACGuidanceItem(
        code="TGD6",
        title="Technical Guidance Document Number 6: Unstabilized Hydrocarbon Liquid Storage Tanks",
        slug="technical-guidance-document-number-6-unstabilized-hydrocarbon-liquid-storage-tanks",
        href_slug="technical-guidance-document-number-6-unstabilized-hydrocarbon-liquid-storage-tanks",
        pdf_filename="2017_OGMP-TGD6-Storage-Tanks_CCAC.pdf",
        description=(
            "Methodologies for estimating flashing, working, and standing methane losses from crude oil "
            "and condensate storage tanks, and mitigation via vapor recovery units (VRUs), enclosed "
            "combustors/flares, and thief hatch maintenance."
        ),
    ),
    CCACGuidanceItem(
        code="TGD7",
        title="Technical Guidance Document Number 7: Well Venting for Liquids Unloading",
        slug="technical-guidance-document-number-7-well-venting-liquids-unloading",
        href_slug="technical-guidance-document-number-7-well-venting-liquids-unloading",
        pdf_filename="2017_OGMP-TGD7-Liquids-unloading_CCAC.pdf",
        description=(
            "Quantification and mitigation methodologies for methane venting during gas well liquids "
            "unloading events, covering plunger lifts, artificial lift, velocity strings, and automated "
            "shut-in/vent minimization practices."
        ),
    ),
    CCACGuidanceItem(
        code="TGD8",
        title="Technical Guidance Document Number 8: Well Venting/Flaring During Well Completion for Hydraulically Fractured Gas",
        slug="technical-guidance-document-number-8-well-ventingflaring-during-well-completion",
        href_slug="technical-guidance-document-number-8-well-ventingflaring-during-well-completion",
        pdf_filename="2017_OGMP-TGD8-Well-completions_CCAC.pdf",
        description=(
            "Guidance on quantifying and mitigating flowback methane emissions from hydraulically "
            "fractured gas well completions using Reduced Emissions Completions (green completions) "
            "and controlled flaring where gas capture is infeasible."
        ),
    ),
    CCACGuidanceItem(
        code="TGD9",
        title="Technical Guidance Document Number 9: Casinghead Gas Venting",
        slug="technical-guidance-document-number-9-casinghead-gas-venting",
        href_slug="technical-guidance-document-number-9-casinghead-gas-venting",
        pdf_filename="2017_OGMP-TGD9-Casinghead-venting_CCAC.pdf",
        description=(
            "Suggested methods to quantify and mitigate continuous or intermittent casinghead gas venting "
            "from oil wells through gas gathering, reinjection, beneficial on-site use, or flaring."
        ),
    ),
    CCACGuidanceItem(
        code="Appendix A",
        title="Appendix A: Conducting Emissions Surveys, Including Emission Detection and Quantification Equipment",
        slug="conducting-emissions-surveys-including-emission-detection-and-quantification-equipment",
        href_slug="conducting-emissions-surveys-including-emission-detection-and-quantification-equipment",
        pdf_filename="2017_OGMP-Appendix-A_CCAC.pdf",
        description=(
            "Cross-cutting reference guide describing leak screening and mass emission quantification "
            "technologies—including OGI cameras, Method 21 FIDs/PIDs, high-volume samplers, bagging, "
            "and acoustic/ultrasonic detectors—and QA/QC protocols for OGMP surveys."
        ),
    ),
)

_ITEM_BY_SLUG: dict[str, CCACGuidanceItem] = {}
for _item in CCAC_GUIDANCE_ITEMS:
    _ITEM_BY_SLUG[_item.slug] = _item
    _ITEM_BY_SLUG[_item.href_slug] = _item


def resolve_resource_item(slug: str) -> CCACGuidanceItem | None:
    """Resolve either URL-encoded or Unicode-decoded /resources/<slug> to its CCACGuidanceItem."""
    clean = slug.strip().strip("/")
    return _ITEM_BY_SLUG.get(clean) or _ITEM_BY_SLUG.get(unquote(clean))


def _cleanup_legacy_mirror_files() -> None:
    """Remove the deprecated index.html, guidance/, and pdfs/ directories."""
    legacy_index = MIRROR_ROOT / "index.html"
    if legacy_index.exists():
        legacy_index.unlink()
    for legacy_dir in (MIRROR_ROOT / "guidance", MIRROR_ROOT / "pdfs"):
        if legacy_dir.exists() and legacy_dir.is_dir():
            shutil.rmtree(legacy_dir, ignore_errors=True)


def build_ccac_html_pages() -> list[CCACGuidanceItem]:
    """Generate the exact CCAC main page and its 10 /resources/<slug> subpages."""
    CONTENT_DIR.mkdir(parents=True, exist_ok=True)
    RESOURCES_HTML_DIR.mkdir(parents=True, exist_ok=True)
    RESOURCES_PDF_DIR.mkdir(parents=True, exist_ok=True)
    _cleanup_legacy_mirror_files()

    list_items_html: list[str] = []
    available_items: list[CCACGuidanceItem] = []

    for item in CCAC_GUIDANCE_ITEMS:
        pdf_path = RESOURCES_PDF_DIR / item.pdf_filename
        if not pdf_path.exists():
            raise FileNotFoundError(
                f"Expected CCAC PDF not found at {pdf_path}. Copy CCAC PDFs into {RESOURCES_PDF_DIR}."
            )
        available_items.append(item)

        list_items_html.append(
            f'          <li>\n'
            f'            <a href="/resources/{html.escape(item.href_slug)}">'
            f"{html.escape(item.title)}</a>\n"
            f'            <p class="doc-desc">{html.escape(item.description)}</p>\n'
            f"          </li>"
        )

        pdf_size_kb = round(pdf_path.stat().st_size / 1024, 1)
        resource_html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{html.escape(item.title)} | Climate &amp; Clean Air Coalition</title>
  <style>
    body {{ font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; margin: 0; background: #f5f7f8; color: #1f2933; line-height: 1.6; }}
    header {{ background: #00557f; color: #ffffff; padding: 20px 32px; }}
    header .org {{ font-size: 13px; letter-spacing: 0.06em; text-transform: uppercase; opacity: 0.9; }}
    main {{ max-width: 900px; margin: 32px auto; background: #ffffff; border: 1px solid #d9e2ec; border-radius: 10px; padding: 32px 36px; }}
    h1 {{ margin-top: 0; font-size: 26px; color: #0b3b59; }}
    .meta {{ display: inline-block; background: #e6f2f8; color: #00557f; padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; margin-bottom: 14px; }}
    .download-box {{ margin-top: 24px; padding: 18px 20px; background: #f0f7fb; border-left: 4px solid #0077b6; border-radius: 6px; }}
    .download-link {{ display: inline-block; margin-top: 8px; padding: 10px 16px; background: #00557f; color: #ffffff; text-decoration: none; border-radius: 6px; font-weight: 600; }}
    .download-link:hover {{ background: #004161; }}
  </style>
</head>
<body>
  <header>
    <div class="org">Climate &amp; Clean Air Coalition &mdash; Oil &amp; Gas Methane Partnership</div>
  </header>
  <main>
    <span class="meta">{html.escape(item.code)} &bull; Resource Document</span>
    <h1>{html.escape(item.title)}</h1>
    <p>{html.escape(item.description)}</p>
    <div class="download-box">
      <div><strong>Official Technical Guidance PDF</strong> ({pdf_size_kb} KB)</div>
      <a class="download-link" href="/sites/default/files/resources/{html.escape(item.pdf_filename)}">
        Download PDF: {html.escape(item.pdf_filename)}
      </a>
    </div>
  </main>
</body>
</html>
"""
        (RESOURCES_HTML_DIR / f"{item.slug}.html").write_text(resource_html, encoding="utf-8")

    def _render_ccac_list_page(subtitle: str, items: list[str]) -> str:
        return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Oil and Gas Methane Partnership Technical Guidance Documents{html.escape(subtitle)} | Climate &amp; Clean Air Coalition</title>
  <style>
    body {{ font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; margin: 0; background: #f5f7f8; color: #1f2933; line-height: 1.65; }}
    header {{ background: #00557f; color: #ffffff; padding: 24px 32px; border-bottom: 4px solid #00a896; }}
    header .org {{ font-size: 13px; letter-spacing: 0.08em; text-transform: uppercase; opacity: 0.9; }}
    header h1 {{ margin: 6px 0 0; font-size: 28px; line-height: 1.25; }}
    main {{ max-width: 960px; margin: 32px auto; background: #ffffff; border: 1px solid #d9e2ec; border-radius: 10px; padding: 34px 40px; }}
    h2 {{ color: #0b3b59; font-size: 20px; margin-top: 26px; border-bottom: 1px solid #e4ebf1; padding-bottom: 6px; }}
    ul.tgd-list {{ list-style: none; padding: 0; margin: 18px 0 0; }}
    ul.tgd-list li {{ padding: 14px 16px; margin-bottom: 12px; border: 1px solid #d9e2ec; border-radius: 8px; background: #fbfdfe; }}
    ul.tgd-list li a {{ font-size: 16px; font-weight: 600; color: #00557f; text-decoration: none; }}
    ul.tgd-list li a:hover {{ text-decoration: underline; }}
    .doc-desc {{ margin: 6px 0 0; font-size: 14px; color: #486581; }}
  </style>
</head>
<body>
  <header>
    <div class="org">Climate &amp; Clean Air Coalition (CCAC)</div>
    <h1>Oil and Gas Methane Partnership Technical Guidance Documents{html.escape(subtitle)}</h1>
  </header>
  <main>
    <p>
      As part of their efforts to reduce methane emissions from upstream oil and gas operations, members of the
      CCAC Oil and Gas Methane Partnership (OGMP) have developed Technical Guidance Documents (TGDs) on each of
      the nine core emission sources covered by the Partnership.
    </p>
    <p>
      The guidance documents present suggested methodologies for quantifying methane emissions from each source
      and describe established mitigation options that Partners should reference when determining if the source
      is &ldquo;mitigated.&rdquo;
    </p>

    <h2>Background on the purpose and development of the TGDs</h2>
    <p>
      The OGMP recognizes that the equipment and processes described in these documents are found in a variety of
      oil and gas operations, including onshore, offshore, and remote, unmanned operations, and therefore the way
      in which the emissions are quantified and mitigated may vary across locations and operational environments.
      As such, operational conditions, as well as logistical, safety and cost considerations, must be evaluated on
      a case-by-case basis.
    </p>
    <p>
      The Technical Guidance Documents have been developed in a consultative process by oil and gas companies,
      NGOs, national governments, and international organizations represented on the partnership&#39;s Steering
      Committee. They are live documents and will undergo regular revision processes.
    </p>

    <h2>Public review process</h2>
    <p>
      In late 2016, the OGMP launched a public review process aimed at increasing the transparency of the Partnership
      and at ensuring that the TGDs take into account the latest scientific and technical developments, and
      quantification and mitigation options for methane emissions from upstream oil and gas operations. The OGMP
      analysed the comments received and revised the TGDs accordingly.
    </p>

    <h2>Technical Guidance Documents</h2>
    <ul class="tgd-list">
{chr(10).join(items)}
    </ul>
  </main>
</body>
</html>
"""

    MAIN_CCAC_HTML_FILE.write_text(_render_ccac_list_page("", list_items_html), encoding="utf-8")
    PART1_CCAC_HTML_FILE.write_text(_render_ccac_list_page(" (Part 1: Documents 1-6)", list_items_html[:6]), encoding="utf-8")
    PART2_CCAC_HTML_FILE.write_text(_render_ccac_list_page(" (Part 2: Documents 6-9 & Appendix A)", list_items_html[5:]), encoding="utf-8")
    return available_items


def ensure_mirror_ready() -> Path:
    """Ensure CCAC local HTML mirror pages and real PDFs are ready on disk."""
    build_ccac_html_pages()
    return MIRROR_ROOT


class _CCACMirrorHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        req_path = self.path.split("?", 1)[0]
        if req_path in (MAIN_CCAC_PATH, f"{MAIN_CCAC_PATH}.html", f"{MAIN_CCAC_PATH}/"):
            body = MAIN_CCAC_HTML_FILE.read_bytes()
            self._send(200, "text/html; charset=utf-8", body)
            return

        if req_path.startswith("/resources/"):
            slug = req_path[len("/resources/") :].removesuffix(".html")
            item = resolve_resource_item(slug)
            if item is not None:
                html_path = RESOURCES_HTML_DIR / f"{item.slug}.html"
                if html_path.exists():
                    self._send(200, "text/html; charset=utf-8", html_path.read_bytes())
                    return

        if req_path.startswith("/sites/default/files/resources/"):
            filename = Path(unquote(req_path[len("/sites/default/files/resources/") :])).name
            pdf_path = (RESOURCES_PDF_DIR / filename).resolve()
            if pdf_path.is_relative_to(RESOURCES_PDF_DIR.resolve()) and pdf_path.exists():
                self._send(200, "application/pdf", pdf_path.read_bytes())
                return

        self._send(404, "text/plain; charset=utf-8", b"Not Found")

    def _send(self, code: int, content_type: str, body: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    items = build_ccac_html_pages()
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", 9000), _CCACMirrorHandler) as httpd:
        print(f"Serving {len(items)} CCAC subpages + PDFs at http://127.0.0.1:9000{MAIN_CCAC_PATH}")
        httpd.serve_forever()


if __name__ == "__main__":
    main()
