import logging
import os
import shutil
import subprocess
import tempfile
from io import BytesIO

logger = logging.getLogger(__name__)


def get_browser_executable():
    """Locate Microsoft Edge or Google Chrome executable."""
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c

    for name in ["msedge", "edge", "chrome", "google-chrome"]:
        p = shutil.which(name)
        if p:
            return p
    return None


def generate_pdf_via_edge(html_content: str) -> bytes:
    """Render HTML content to PDF using headless Edge/Chrome with Skia engine."""
    browser_exe = get_browser_executable()
    if not browser_exe:
        raise RuntimeError("No headless browser (Edge/Chrome) found on the system.")

    with tempfile.TemporaryDirectory() as tmp_dir:
        input_html_path = os.path.join(tmp_dir, "document.html")
        output_pdf_path = os.path.join(tmp_dir, "output.pdf")

        with open(input_html_path, "w", encoding="utf-8") as f:
            f.write(html_content)

        cmd = [
            browser_exe,
            "--headless",
            "--disable-gpu",
            "--run-all-compositor-stages-before-draw",
            "--no-pdf-header-footer",
            f"--print-to-pdf={output_pdf_path}",
            input_html_path,
        ]

        result = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            logger.error("Browser PDF generation failed: %s", result.stderr)
            raise RuntimeError(
                f"Browser exited with code {result.returncode}: {result.stderr}"
            )

        if not os.path.exists(output_pdf_path):
            raise RuntimeError("Browser PDF generation did not produce an output file.")

        with open(output_pdf_path, "rb") as f:
            return f.read()


def generate_pdf_via_weasyprint(html_content: str) -> bytes:
    """Fallback generator using WeasyPrint (preserves CSS Grid/Flexbox & Arabic RTL)."""
    from weasyprint import HTML

    return HTML(string=html_content).write_pdf()


def generate_pdf_via_xhtml2pdf(html_content: str) -> bytes:
    """Fallback generator using xhtml2pdf library."""

    from xhtml2pdf import pisa

    output = BytesIO()
    pisa_status = pisa.CreatePDF(html_content, dest=output)
    if pisa_status.err:
        raise RuntimeError(f"xhtml2pdf error: {pisa_status.err}")
    return output.getvalue()


def render_html_to_pdf(html_content: str) -> bytes:
    """
    Main function to convert HTML to high-quality PDF.
    Prefers Microsoft Edge/Chrome (Skia), then WeasyPrint, with xhtml2pdf as last resort.
    """
    try:
        return generate_pdf_via_edge(html_content)
    except Exception as edge_err:
        logger.warning(
            "Primary Edge/Chrome PDF generation failed (%s), trying WeasyPrint",
            edge_err,
        )
        try:
            return generate_pdf_via_weasyprint(html_content)
        except Exception as wp_err:
            logger.warning(
                "WeasyPrint PDF fallback unavailable/failed (%s), falling back to xhtml2pdf",
                wp_err,
            )
            return generate_pdf_via_xhtml2pdf(html_content)
