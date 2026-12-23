# Data Capture — experiment, not production

This standalone local proof of concept deliberately does not load Django, modify the live database, persist screenshots, or send images to an external service. Only use approved engineering data and approved local software in the authorized environment. The preview is a research aid, not an engineering authority.

## Requirements
- Python with Pillow (install via the approved software process if not present).
- An approved local Tesseract OCR executable with English language data.
- Windows browser and Snipping Tool for the intended workflow.

Run from the project root:

    python data_capture_preview.py

If Tesseract is not on PATH, point to the approved installation, e.g.:

    python data_capture_preview.py --tesseract "C:\Program Files\Tesseract-OCR\tesseract.exe"

Open http://127.0.0.1:8765/ on the same computer. Use Windows + Shift + S, paste with Ctrl+V, select a capture type, drag a rectangle, then press Read selection. Repeat with additional snippets. Compare OCR text against each displayed crop and correct manually. Close the page and stop the server with Ctrl+C after testing.

The preview keeps raw captures and editable recognition results in the browser session. It intentionally does not associate flag references automatically, determine applicability, write to the app database, or implement source retention. Select the entire text of a flag definition, including its number, and capture drawing/PL information separately. Effectivity recognition is text only, not an applicability judgment. Use fictional test captures until screenshot handling and retention have been approved.

Run synthetic tests from root:

    python -m unittest test_data_capture_preview

Next: evaluate representative authorized snippets; record actual error rates and manual correction burden; then design reviewed fields, drawing/PL provenance, multi-drawing flag matching, effectivity history, and optional locally stored source captures and coordinated backups. Keep the existing application branch and production database unchanged; use a separate local database snapshot for any later integration tests. Do not publish engineering files or real database copies to GitHub.
