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

Open http://127.0.0.1:8765/ on the same computer. Keep the test session separate from the shop app. Use fictional data until local handling and retention are approved.

## Automatic capture (default)

Paste text or an image into the blue area. Images automatically run full-image local OCR; text bypasses OCR. Suggestions go straight to the draft, unreviewed, including unmatched notes and uncertain identifiers. Use the evidence controls to correct or remove them. Enable Review suggestions before adding to use the previous selection dialog. Crop manually if full-image OCR misses a region.

Optionally start with `--catalog-db "C:\\approved-test\\snapshot.sqlite3"` in addition to your usual arguments. Use only an approved, closed, consistent local database snapshot, not the live or network database. The preview reads part identifiers and descriptions from core_part, in memory, with SQLite read-only immutable mode. It does not train Tesseract, modify the database, upload the catalog, or establish part applicability. The catalog only supplies exact identifier matches and description hints. Do not commit the snapshot.

## Optional review-first test

Enable Review suggestions before adding before following these steps.

1. Copy the text `15,16,17A`. Click the blue paste area and press Ctrl+V. Review the callouts and choose **Add selected to draft**.
2. Copy this whole sample and paste it into the same area.

        FL 12 SAMPLE ONLY
        FL 15 TEST SEAL
        CONTINUED TEST TEXT
        FL 16 TEST TORQUE
        FL 17A TEST BOND

3. Check that only 15, 16 and 17A start selected. Compare each row with the original. Edit the proposed fields and IDs as needed. Adding suggestions leaves them unreviewed. Open Review in the draft to check each source and association.
4. Choose **Another drawing / PL** for a different pair. Paste the same definitions. None should start selected until the new reference has matching callouts. If starting from a PL, select the desired definitions manually.

Copy only the relevant rows. A line starting with FL, FLAG or FLAG NOTE and an ID starts a note. Following lines stay with it until another recognized marker. Check for footers, revision marks and merged rows. Prefer separate pastes for labeled part information, drawing references and definitions. Unclear identifiers require manual selection. Category hints use keywords and cannot establish requirements or effectivity.

For images use Windows + Shift + S, paste, choose a capture type and drag a box. Choose **Scan area for suggestions** to try multiple rows or use a specific type for a targeted crop. Compare the result with the source. Use IVT separately for location.

Reloading or clearing the page discards the draft and evidence. Stop the server with Ctrl+C after testing. Never commit real engineering data or database copies.

## Local tests

    python -m unittest test_data_capture_preview
    node test_capture_paste.cjs

Node is optional for testing the client logic with simulated controls. Test clipboard behavior separately in your Windows browser.
