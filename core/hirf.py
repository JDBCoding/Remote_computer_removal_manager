"""Local reference search only. A missing text match is never a finding of no requirement."""
import hashlib
import re
from io import BytesIO
from django.db import transaction
from .models import Connector, HIRFReference

MAX_BYTES = 20 * 1024 * 1024
MAX_PAGES = 500
TOKEN = re.compile(r"[A-Z0-9]+(?:[_.\/-][A-Z0-9]+)*(?:\([0-9]+\))?")


def extract_text(raw):
    if not raw.startswith(b"%PDF-") or len(raw) > MAX_BYTES:
        raise ValueError("Choose a PDF up to 20 MB.")
    from pypdf import PdfReader
    try:
        reader = PdfReader(BytesIO(raw))
        if reader.is_encrypted or not 0 < len(reader.pages) <= MAX_PAGES:
            raise ValueError("Encrypted PDFs and PDFs exceeding 500 pages are not supported.")
        pages = [(page.extract_text() or "") for page in reader.pages]
        if not any(text.strip() for text in pages):
            raise ValueError("No searchable text found. Use an approved searchable PDF.")
        if sum(map(len, pages)) > 8_000_000:
            raise ValueError("Extracted text is too large.")
        return pages
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Unable to read this PDF. The existing reference was preserved.") from exc


def index_pages(pages):
    index = {}
    for number, page in enumerate(pages, 1):
        for token in set(TOKEN.findall(page.upper())):
            index.setdefault(token, []).append(number)
    return index


def matching_pages(identifier, pages, index):
    identifier = identifier.strip().upper()
    if TOKEN.fullmatch(identifier):
        return index.get(identifier, [])
    # Preserve multi-token identifiers; do not use partial matches.
    pattern = re.compile(r"(?<![A-Z0-9_./-])" + re.escape(identifier) + r"(?![A-Z0-9_./-]|\([0-9]+\))")
    return [number for number, page in enumerate(pages, 1) if pattern.search(page.upper())]



# A contents entry starts with a numbered heading and ends in a dotted
# leader and page number. Do not treat body-text mentions as headings.
CONTENTS_START = re.compile(r"(?m)^[ \t]*(\d+(?:\.\d+){2,})[ \t]+")
CONTENTS_END = re.compile(r"(?:(?:\.[ \t]*){3,}|…+)\s*\d+\b")


def contents_entries(identifier, pages, candidates):
    identifier = identifier.strip().upper()
    entries = {}
    for number in candidates:
        page = pages[number - 1]
        starts = list(CONTENTS_START.finditer(page))
        for i, start in enumerate(starts):
            end = starts[i + 1].start() if i + 1 < len(starts) else len(page)
            body = page[start.end():end]
            leader = CONTENTS_END.search(body)
            if not leader:
                continue
            label = " ".join(body[:leader.start()].split())
            # Match the heading's primary identifier, not a mating part
            # or an identifier mentioned in its descriptive text.
            token = TOKEN.match(label.upper())
            if not token or token.group() != identifier:
                continue
            section = start.group(1)
            entry = entries.setdefault(section, {"section": section, "label": label, "pages": []})
            if number not in entry["pages"]:
                entry["pages"].append(number)
    return sorted(entries.values(), key=lambda entry: tuple(map(int, entry["section"].split("."))))


def identifier_variants(identifier):
    """Search exact D/DM aliases, including the existing optional leading zero."""
    identifier = identifier.strip().upper()
    match = re.fullmatch(r"(DM?)([0-9]+[A-Z]*)", identifier)
    if not match:
        return (identifier,)
    prefix, suffix = match.groups()
    other = "DM" if prefix == "D" else "D"
    variants = [identifier]
    # Preserve the existing single-zero rule; never strip multiple zeros.
    zero = re.fullmatch(r"(0?)([1-9][0-9]*[A-Z]*)", suffix)
    if zero:
        alternate = ("" if zero.group(1) else "0") + zero.group(2)
        variants.append(prefix + alternate)
    variants.append(other + suffix)
    if zero:
        variants.append(other + alternate)
    return tuple(variants)


def lookup_identifier(identifier, pages, index):
    """Combine exact alias searches; deduplicate sections within a document."""
    matches = set()
    entries = {}
    for variant in identifier_variants(identifier):
        candidates = matching_pages(variant, pages, index)
        matches.update(candidates)
        for entry in contents_entries(variant, pages, candidates):
            section = entry["section"]
            if section not in entries:
                entries[section] = {**entry, "matched_identifiers": [variant]}
            else:
                existing = entries[section]
                existing["pages"] = sorted(set(existing["pages"]) | set(entry["pages"]))
                existing["matched_identifiers"].append(variant)
    return sorted(matches), sorted(entries.values(),
                                   key=lambda entry: tuple(map(int, entry["section"].split("."))))


def prefix_ambiguity(entries):
    """Distinct D and DM section sets require review, not an assumed equivalence."""
    sections = {"D": set(), "DM": set()}
    for entry in entries:
        for identifier in entry["matched_identifiers"]:
            prefix = "DM" if identifier.startswith("DM") else "D"
            sections[prefix].add(entry["section"])
    return bool(sections["D"] and sections["DM"] and sections["D"] != sections["DM"])


def reference_indexes():
    return {ref.coordinate_system: (ref, index_pages(ref.pages))
            for ref in HIRFReference.objects.defer("pdf_data").all()}


def cross_reference_matches(identifier, assigned, references):
    """Report document search results without changing the assigned category."""
    results = {}
    for category in (assigned, *[key for key in ("airplane", "boom") if key != assigned]):
        if category not in references:
            results[category] = {"state": "unavailable", "entries": []}
            continue
        ref, idx = references[category]
        matches, entries = lookup_identifier(identifier, ref.pages, idx)
        results[category] = {
            "state": "matched" if entries else ("unresolved" if matches else "no_match"),
            "drawing": ref.drawing, "sheet": ref.sheet, "revision": ref.revision,
            "digest": ref.digest, "entries": entries, "prefix_ambiguity": prefix_ambiguity(entries),
        }
    return results


def sync_hirf(connector, reference=None, index=None, references=None):
    if references is None:
        references = reference_indexes()
    if reference is None and connector.coordinate_system in references:
        reference, index = references[connector.coordinate_system]
    results = cross_reference_matches(connector.connector_id, connector.coordinate_system, references)
    if reference is None:
        reference = HIRFReference.objects.defer("pdf_data").filter(pk=connector.coordinate_system).first()
    both_documents = all(results.get(category, {}).get("state") == "matched"
                         for category in ("airplane", "boom"))
    current = list(connector.requirements.filter(requirement_type="HIRF"))
    previous = connector.hirf_status
    evidence = {}
    if reference:
        if index is None:
            index = index_pages(reference.pages)
        matches, entries = lookup_identifier(connector.connector_id, reference.pages, index)
        evidence = {"drawing": reference.drawing, "sheet": reference.sheet, "revision": reference.revision,
                    "digest": reference.digest, "pages": sorted({p for entry in entries for p in entry["pages"]}),
                    "entries": entries}
        if entries:
            status = "found"
            note = "\n".join(entry["section"] for entry in entries)
            if both_documents:
                note = "\n".join(
                    f"{category.upper()}: {result['drawing']} SHT {result['sheet']} REV {result['revision']} — "
                    + ", ".join(entry["section"] for entry in result["entries"])
                    for category, result in results.items()
                )
            if not any(req.automatic for req in current):
                connector.requirements.create(requirement_type="HIRF", note=note, automatic=True)
            else:
                connector.requirements.filter(requirement_type="HIRF", automatic=True).update(note=note)
        elif current and (previous in ("found", "review") or any(r.automatic for r in current)):
            status = "review"
        else:
            status = "not_confirmed"
    else:
        status = "review" if current and (previous in ("found", "review") or any(r.automatic for r in current)) else "incomplete"
    evidence["references"] = results
    opposite = next((result for category, result in results.items()
                     if category != connector.coordinate_system), {})
    if both_documents:
        evidence["both_documents"] = True
    if opposite.get("state") == "matched" and not both_documents:
        evidence["review_reason"] = "classification_mismatch"
        status = "review"
    elif any(prefix_ambiguity(result["entries"]) for result in results.values()):
        evidence["review_reason"] = "prefix_ambiguity"
        status = "review"
    elif status != "review" and any(result["state"] in ("unavailable", "unresolved") for result in results.values()):
        status = "incomplete"
    type(connector).objects.using(connector._state.db).filter(pk=connector.pk).update(
        hirf_status=status, hirf_evidence=evidence)
    connector.hirf_status, connector.hirf_evidence = status, evidence
    return status


@transaction.atomic
def replace_reference(*, coordinate_system, drawing, sheet, revision, filename, raw, pages):
    reference, _ = HIRFReference.objects.update_or_create(
        coordinate_system=coordinate_system,
        defaults={"drawing": drawing, "sheet": sheet, "revision": revision, "filename": filename,
                  "digest": hashlib.sha256(raw).hexdigest(), "pdf_data": raw, "pages": pages})
    return refresh_connector_requirements()


def refresh_connector_requirements():
    references = reference_indexes()
    counts = {}
    for connector in Connector.objects.all().iterator():
        status = sync_hirf(connector, references=references)
        counts[status] = counts.get(status, 0) + 1
    return counts


@transaction.atomic
def refresh_saved_references():
    """Re-extract the stored PDFs and update all automatic lookup notes."""
    for reference in HIRFReference.objects.select_for_update().all():
        reference.pages = extract_text(bytes(reference.pdf_data))
        reference.save(update_fields=["pages"])
    return refresh_connector_requirements()

