"""Read scanned pages with Windows' offline English OCR, when available."""
import json
import re
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory


def read(path, pages: list[int]) -> list[dict]:
    if sys.platform != "win32" or not pages:
        return []
    import pypdfium2 as pdfium

    script = Path(__file__).with_name("windows_ocr.ps1")
    with TemporaryDirectory(prefix="assistive-ocr-", ignore_cleanup_errors=True) as folder:
        try:
            with pdfium.PdfDocument(str(path)) as pdf:
                for number in pages:
                    with closing(pdf[number - 1]) as page:
                        scale = min(2, 3500 / max(page.get_size()))
                        with closing(page.render(scale=scale)) as bitmap:
                            bitmap.to_pil().save(Path(folder) / f"{number}.png", compress_level=1)
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(script), "-Directory", folder],
                capture_output=True, encoding="utf-8", check=True, timeout=20 + 5 * len(pages),
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            rows = json.loads(result.stdout)
        except (OSError, subprocess.SubprocessError, ValueError, pdfium.PdfiumError):
            return []
    return [block for row in rows if row["page"] in pages
            and len(re.findall(r"[A-Za-z]{2,}", " ".join(b["text"] for b in row["blocks"]))) >= 8
            for block in row["blocks"]]
