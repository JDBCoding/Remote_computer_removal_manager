"""Administrator-only SpreadsheetML parts import. Coordinates are provisional reference data."""
import hashlib
import math
import re
import xml.etree.ElementTree as ET
from django.db import transaction
from .models import Part, PartInstallation, DrawingReference

NS = "{urn:schemas-microsoft-com:office:spreadsheet}"
FIELDS = ("Part Number", "Part Name", "Part Number (top level)", "Part Number (next higher)", "Part Number (assembly)", "X min", "X max", "Y min", "Y max", "Z min", "Z max")
OPTIONAL = set(FIELDS[2:5])
MAX_BYTES = 20 * 1024 * 1024

def normalize(s):
    return " ".join(s.casefold().split())

def clean(s):
    return s.strip().split()[0].upper() if s.strip() else ""

def read_rows(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError("File exceeds 20 MB.")
    # Reject DTD/entity declarations, including UTF-16/32 encodings.
    if re.search(br"<!\s*(DOCTYPE|ENTITY)", raw.replace(b"\x00", b""), re.I):
        raise ValueError("XML declarations for DTDs or entities are not supported.")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError("Invalid SpreadsheetML XML.") from exc
    tables = root.findall(f"{NS}Worksheet/{NS}Table")
    if len(tables) != 1:
        raise ValueError("Expected one SpreadsheetML worksheet.")
    rows = []
    for row in tables[0].findall(f"{NS}Row"):
        values = []
        for cell in row.findall(f"{NS}Cell"):
            idx = int(cell.get(NS + "Index", len(values) + 1))
            if idx <= len(values) or idx > 512:
                raise ValueError("Invalid cell index.")
            values.extend([""] * (idx - len(values) - 1))
            values.append(cell.findtext(NS + "Data", default=""))
        if any(v.strip() for v in values):
            rows.append(values)
    if not rows:
        raise ValueError("No rows found.")
    # Header may follow a title or proprietary notice.
    known = {normalize(s) for s in FIELDS}
    candidates = [(len(known.intersection(map(normalize, row))), i) for i, row in enumerate(rows[:30]) if len(row) >= 2]
    if not candidates:
        raise ValueError("No header found.")
    header_index = max(candidates, key=lambda pair: (pair[0], -pair[1]))[1]
    return rows[header_index], rows[header_index + 1:]

def detect(headers):
    result = {}
    for field in FIELDS:
        matches = [i for i, h in enumerate(headers) if normalize(h) == normalize(field)]
        result[field] = matches[0] if len(matches) == 1 else None
    return result

def validate_mapping(headers, mapping):
    used = []
    for field in FIELDS:
        idx = mapping.get(field)
        if idx is None:
            if field not in OPTIONAL:
                raise ValueError("Map required field: " + field)
        elif not isinstance(idx, int) or not 0 <= idx < len(headers):
            raise ValueError("Invalid column mapping.")
        else:
            used.append(idx)
    if len(used) != len(set(used)):
        raise ValueError("Each source column may only be mapped once.")

def analyze(raw, mapping=None):
    headers, rows = read_rows(raw)
    mapping = detect(headers) if mapping is None else mapping
    validate_mapping(headers, mapping)
    records = {}
    errors = []
    warnings = []
    source_count = 0
    for n, row in enumerate(rows, 1):
        if len([v for v in row if v.strip()]) == 1 and any("proprietary data" in v.casefold() for v in row):
            continue
        source_count += 1
        def get(field):
            idx = mapping.get(field)
            return row[idx] if idx is not None and idx < len(row) else ""
        try:
            pn = clean(get(FIELDS[0]))
            description = get(FIELDS[1])
            if not pn or len(pn) > 15 or not description.strip() or len(description) > 60:
                raise ValueError("Missing or oversized part number/description.")
            drawings = list(dict.fromkeys(clean(s) for f in FIELDS[2:5] for s in get(f).split("<") if clean(s)))
            if any(len(d) > 50 for d in drawings):
                raise ValueError("Oversized drawing number.")
            bounds = [float(get(f)) for f in FIELDS[5:]]
            if not all(map(math.isfinite, bounds)) or any(bounds[i] > bounds[i+1] for i in (0,2,4)):
                raise ValueError("Invalid coordinate bounds.")
            # Store source midpoints as reference only; do not represent an
            # unverified engineering conversion as an approved location.
            mid = tuple(bounds[i]/2 + bounds[i+1]/2 for i in (0,2,4))
            key = (pn, mid)
            if key not in records:
                records[key] = {"pn": pn, "description": description, "mid": mid, "drawings": [], "bounds": bounds}
            elif records[key]["description"] != description:
                warnings.append(f"Data row {n}: conflicting description; first retained.")
            rec = records[key]
            rec["drawings"] = list(dict.fromkeys(rec["drawings"] + drawings))
        except (ValueError, OverflowError) as exc:
            errors.append(f"Data row {n}: {exc}")
    return {"records": list(records.values()), "errors": errors, "warnings": warnings,
            "source_count": source_count, "parts": len({r["pn"] for r in records.values()}),
            "locations": len(records), "drawings": sum(len(r["drawings"]) for r in records.values()),
            "duplicates": source_count - len(errors) - len(records)}

@transaction.atomic
def import_records(report):
    if not report["records"]:
        raise ValueError("No importable records.")
    if report["errors"]:
        raise ValueError("Resolve invalid rows before importing.")
    counts = dict(parts=0, locations=0, drawings=0)
    for rec in report["records"]:
        part, created = Part.objects.get_or_create(part_number=rec["pn"], defaults={"description": rec["description"]})
        counts["parts"] += created
        # Stable source identity, independent of future coordinate conversion.
        digest = hashlib.sha256(repr(rec["mid"]).encode()).hexdigest()[:24]
        name = "XML reference " + digest
        note = "Unverified source XYZ midpoint: " + ", ".join(map(str, rec["mid"])) + "\nSource bounds: " + ", ".join(map(str, rec["bounds"]))
        loc, created = PartInstallation.objects.get_or_create(part=part, name=name, defaults={"notes": note})
        counts["locations"] += created
        for dwg in rec["drawings"]:
            if not loc.drawing_refs.filter(dwg__iexact=dwg).exists():
                DrawingReference.objects.create(installation=loc, dwg=dwg, sht="", rev="")
                counts["drawings"] += 1
    return counts
