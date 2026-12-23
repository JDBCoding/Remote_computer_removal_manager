import io
import shutil
import sqlite3
import tempfile
from pathlib import Path
import unittest

from PIL import Image, ImageDraw, ImageFont

from data_capture_preview import extract_text, load_catalog


def example(text):
    image = Image.new("RGB", (900, 150), "white")
    # Pillow's bundled font is scalable with current Pillow versions.
    font = ImageFont.load_default(size=55)
    ImageDraw.Draw(image).text((30, 35), text, fill="black", font=font)
    bbox = ImageDraw.Draw(image).textbbox((30, 35), text, font=font)
    image = image.crop((bbox[0]-5,bbox[1]-5,bbox[2]+5,bbox[3]+5))
    data = io.BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


class CaptureTests(unittest.TestCase):
    def test_catalog_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "snapshot.sqlite3"
            with sqlite3.connect(path) as conn:
                conn.execute("CREATE TABLE core_part (part_number TEXT, description TEXT)")
                conn.execute("INSERT INTO core_part VALUES ('test-123', 'SAMPLE ITEM')")
            before = path.read_bytes()
            self.assertEqual(load_catalog(path), {"TEST-123": "SAMPLE ITEM"})
            self.assertEqual(path.read_bytes(), before)
        self.assertEqual(load_catalog(None), {})

    def test_invalid_kind(self):
        with self.assertRaises(ValueError):
            extract_text(example("TEST"), "unsupported", "not-used")

    def test_invalid_image(self):
        with self.assertRaises(ValueError):
            extract_text(b"invalid", "part", "not-used")

    @unittest.skipUnless(shutil.which("tesseract"), "Local Tesseract not installed")
    def test_part_number(self):
        self.assertEqual(extract_text(example("824-345672-1"), "part", shutil.which("tesseract")), "824-345672-1")

    @unittest.skipUnless(shutil.which("tesseract"), "Local Tesseract not installed")
    def test_flag_number(self):
        self.assertEqual(extract_text(example("19A"), "flag_id", shutil.which("tesseract")), "19A")
        self.assertEqual(extract_text(example("19"), "flag_id", shutil.which("tesseract")), "19")


if __name__ == "__main__":
    unittest.main()
