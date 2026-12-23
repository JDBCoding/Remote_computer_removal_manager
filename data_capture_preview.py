"""Standalone, local-only Data Capture experiment. No Django or database writes."""
import argparse
import io
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 12_000_000
KINDS = {
    "part": 8, "nomenclature": 7, "drawing": 6, "flag_id": 7,
    "flag_definition": 6, "effectivity": 6, "general": 6, "pl": 6, "area": 11,
}


def extract_text(data, kind, executable):
    if kind not in KINDS:
        raise ValueError("Select a supported capture type.")
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Crop must be between 1 byte and 8 MB.")
    try:
        with Image.open(io.BytesIO(data)) as original:
            if original.format != "PNG" or original.width * original.height > MAX_PIXELS:
                raise ValueError("Only PNG crops up to 12 megapixels are supported.")
            image = ImageOps.autocontrast(ImageOps.grayscale(original))
            # Enlarge small crops without exceeding the pixel budget.
            factor = min(3, max(1, 160 / image.height), (MAX_PIXELS / (image.width * image.height)) ** 0.5)
            if factor > 1.1:
                image = image.resize((int(image.width * factor), int(image.height * factor)), Image.Resampling.LANCZOS)
            if sum(image.histogram()[:128]) > image.width * image.height * 0.65:
                image = ImageOps.invert(image)
            image = ImageOps.expand(image, border=10, fill=255)
            output = io.BytesIO()
            image.save(output, format="PNG")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Invalid image crop.") from exc
    args = [executable, "stdin", "stdout", "-l", "eng", "--psm", str(KINDS[kind])]
    result = subprocess.run(args, input=output.getvalue(), capture_output=True, timeout=30, check=True)
    return result.stdout.decode("utf-8", errors="replace").strip()


def load_catalog(path):
    """Read only identifiers and descriptions from a closed, approved snapshot."""
    if not path:
        return {}
    source = Path(path).resolve(strict=True)
    if not source.is_file():
        raise ValueError("Catalog must be a local database snapshot file.")
    with sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True) as conn:
        return {str(pn).strip().upper(): str(desc or "") for pn, desc in
                conn.execute("SELECT part_number, description FROM core_part")
                if pn}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--tesseract", default=os.getenv("TESSERACT_CMD") or shutil.which("tesseract"))
    parser.add_argument("--catalog-db", help="Optional approved, closed local database snapshot (read only).")
    args = parser.parse_args()
    if not args.tesseract:
        parser.error("Tesseract is not available. Install an approved local version or specify --tesseract.")
    token = secrets.token_urlsafe(32)
    page = Path(__file__).with_name("data_capture_preview.html").read_text(encoding="utf-8").replace("__CAPTURE_TOKEN__", token)
    try:
        catalog = load_catalog(args.catalog_db)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.error(f"Cannot read catalog snapshot: {exc}")
    # Escape HTML-significant characters before embedding JSON in a script.
    encoded = json.dumps(catalog, ensure_ascii=True).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    page = page.replace("__CAPTURE_CATALOG__", encoded)
    origin = f"http://127.0.0.1:{args.port}"

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, content, mime):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(content)

        def result(self, status, **values):
            self.reply(status, json.dumps(values).encode(), "application/json; charset=utf-8")

        def do_GET(self):
            if self.path == "/" and self.headers.get("Host") == f"127.0.0.1:{args.port}":
                self.reply(200, page.encode(), "text/html; charset=utf-8")
            else:
                self.result(404, error="Not found.")

        def do_POST(self):
            if (self.path != "/ocr" or self.headers.get("Origin") != origin
                    or self.headers.get("Host") != f"127.0.0.1:{args.port}"
                    or self.headers.get("X-Capture-Token") != token):
                self.result(403, error="Local capture request only.")
                return
            if self.headers.get("Content-Type") != "image/png":
                self.result(415, error="PNG required.")
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= MAX_BYTES:
                    raise ValueError("Crop must be between 1 byte and 8 MB.")
                data = self.rfile.read(length)
                if len(data) != length:
                    raise ValueError("Incomplete upload.")
                text = extract_text(data, self.headers.get("X-Capture-Kind"), args.tesseract)
                self.result(200, text=text)
            except ValueError as exc:
                self.result(400, error=str(exc))
            except (subprocess.SubprocessError, OSError):
                self.result(503, error="Local OCR failed. Check the Tesseract installation and retry.")

        def log_message(self, format, *args):
            # Do not log source image contents or recognition results.
            pass

    print(f"Data Capture preview: {origin} (Ctrl+C to stop). No database writes.")
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
