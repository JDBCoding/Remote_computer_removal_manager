"""Administrator-only SpreadsheetML parts import. Coordinates are provisional reference data."""
import hashlib
import math
import re
import xml.etree.ElementTree as ET
from django.db import transaction
from django.db.models import Q
from .models import Part, PartInstallation, DrawingReference
from .location_names import names_in_reference_frame, display_name, refresh_location_names, location_version

NS = "{urn:schemas-microsoft-com:office:spreadsheet}"
FIELDS = ("Part Number", "Part Name", "Part Number (top level)", "Part Number (next higher)", "Part Number (assembly)", "X min", "X max", "Y min", "Y max", "Z min", "Z max")
OPTIONAL = set(FIELDS[2:5])
MAX_BYTES = 20 * 1024 * 1024
CONVERSION_VERSION = "provisional-boom-v1"
AIRPLANE_VERSION = "airplane-midpoint-v1"
COORDINATE_MODES = {"airplane": AIRPLANE_VERSION, "boom": CONVERSION_VERSION}


def boom_coordinates(mid):
    """Apply the user-supplied provisional True XYZ to boom transform."""
    x, y, z = mid
    dx, dz = x - 1652.41655, z - 136.04685
    values = (0.97806976 * dx + 0.20827758 * dz, y,
              -0.20827758 * dx + 0.97806976 * dz)
    return format_coordinates(values)


def format_coordinates(values):
    if len(values) != 3 or not all(map(math.isfinite, values)):
        raise ValueError("Invalid location coordinates.")
    result = tuple("0.000" if (s := f"{value:.3f}") == "-0.000" else s for value in values)
    if any(len(s) > 20 for s in result):
        raise ValueError("Location coordinate exceeds storage length.")
    return result


def coordinates_for_version(mid, version):
    if version == CONVERSION_VERSION:
        return boom_coordinates(mid)
    if version == AIRPLANE_VERSION:
        return format_coordinates(mid)
    raise ValueError("Unknown XML coordinate system.")


def normalize(s):
    return " ".join(s.casefold().split())

def clean(s):
    # Exported part-number fields (including drawing hierarchy fields) can
    # carry trailing numeric occurrence IDs, e.g. TEST-001(27).
    # Strip them before grouping, length validation or drawing deduplication.
    token = s.strip().split()[0].upper() if s.strip() else ""
    return re.sub(r"(?:\([0-9]+\))+$", "", token)

def _table_rows(table):
    rows = []
    for row in table.findall(f"{NS}Row"):
        values = []
        for cell in row.findall(f"{NS}Cell"):
            idx = int(cell.get(NS + "Index", len(values) + 1))
            if idx <= len(values) or idx > 512:
                raise ValueError("Invalid cell index.")
            values.extend([""] * (idx - len(values) - 1))
            values.append(cell.findtext(NS + "Data", default=""))
        if any(v.strip() for v in values):
            rows.append(values)
    return rows


def _header_candidate(rows):
    # Header may follow a title or proprietary notice.
    known = {normalize(s) for s in FIELDS}
    required = {normalize(s) for s in FIELDS if s not in OPTIONAL}
    candidates = []
    for i, row in enumerate(rows[:30]):
        if len(row) < 2:
            continue
        normalized = list(map(normalize, row))
        unique = {h for h in normalized if normalized.count(h) == 1}
        candidates.append((len(required & unique), len(known & unique), -i))
    return max(candidates, default=None)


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
    if root.tag != NS + "Workbook":
        raise ValueError("Expected a SpreadsheetML Workbook.")
    sheets = root.findall(f"{NS}Worksheet")
    if not sheets:
        raise ValueError("No SpreadsheetML worksheets found.")
    candidates = []
    required_count = len(set(FIELDS) - OPTIONAL)
    for sheet in sheets:
        tables = sheet.findall(f"{NS}Table")
        if not tables:
            continue
        if len(tables) != 1:
            raise ValueError("A worksheet contains multiple tables; unable to select safely.")
        rows = _table_rows(tables[0])
        score = _header_candidate(rows)
        if score is not None:
            candidates.append((score, rows))
    if not candidates:
        raise ValueError("No worksheet with a usable header row was found.")
    complete = [(score, rows) for score, rows in candidates if score[0] == required_count]
    if len(complete) > 1:
        raise ValueError("More than one worksheet contains all required part and XYZ columns. Cannot choose one safely.")
    if complete:
        score, rows = complete[0]
    else:
        # Keep manual mapping available for a single best candidate, but do not
        # silently select between equally plausible worksheets.
        best = max(score[:2] for score, _ in candidates)
        matches = [(score, rows) for score, rows in candidates if score[:2] == best]
        if len(matches) != 1:
            raise ValueError("No unique parts worksheet found. Multiple worksheets have equally matching headers.")
        score, rows = matches[0]
    header_index = -score[2]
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

def analyze(raw, mapping=None, *, coordinate_mode="boom"):
    if coordinate_mode not in COORDINATE_MODES:
        raise ValueError("Choose airplane or boom coordinates.")
    version = COORDINATE_MODES[coordinate_mode]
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
            description = get(FIELDS[1]).strip().upper()
            pn_limit = Part._meta.get_field("part_number").max_length
            description_limit = Part._meta.get_field("description").max_length
            if not pn:
                raise ValueError("Missing part number.")
            if len(pn) > pn_limit:
                raise ValueError(f"Part number is {len(pn)} characters; maximum is {pn_limit}.")
            if not description:
                raise ValueError("Missing part description.")
            if len(description) > description_limit:
                raise ValueError(f"Part description is {len(description)} characters; maximum is {description_limit}.")
            drawings = list(dict.fromkeys(clean(s) for f in FIELDS[2:5] for s in get(f).split("<") if clean(s)))
            if any(len(d) > 50 for d in drawings):
                raise ValueError("Oversized drawing number.")
            bounds = [float(get(f)) for f in FIELDS[5:]]
            if not all(map(math.isfinite, bounds)) or any(bounds[i] > bounds[i+1] for i in (0,2,4)):
                raise ValueError("Invalid coordinate bounds.")
            # Preserve the exact legacy midpoint identity so re-upload repairs the same locations.
            mid = tuple(bounds[i]/2 + bounds[i+1]/2 for i in (0,2,4))
            coordinates = coordinates_for_version(mid, version)
            key = (pn, mid)
            if key not in records:
                records[key] = {"pn": pn, "description": description, "mid": mid, "coordinates": coordinates, "conversion": version, "drawings": [], "bounds": bounds}
            elif records[key]["description"] != description:
                warnings.append(f"Data row {n}: conflicting description; first retained.")
            rec = records[key]
            rec["drawings"] = list(dict.fromkeys(rec["drawings"] + drawings))
        except (ValueError, OverflowError) as exc:
            errors.append(f"Data row {n}: {exc}")
    return {"records": list(records.values()), "errors": errors, "warnings": warnings, "coordinate_mode": coordinate_mode,
            "source_count": source_count, "parts": len({r["pn"] for r in records.values()}),
            "locations": len(records), "drawings": sum(len(r["drawings"]) for r in records.values()),
            "duplicates": source_count - len(errors) - len(records)}

def source_key(rec):
    return hashlib.sha256(repr(rec["mid"]).encode()).hexdigest()[:24]


def source_identity(rec):
    return "XML reference " + source_key(rec)


def default_location_name(rec):
    # Follow the existing unnamed-location convention; never expose import IDs.
    return "DEFAULT"


def source_note(rec):
    # Same prefix as the previous importer; keep raw XYZ and bounds for traceability.
    return ("Unverified source XYZ midpoint: " + ", ".join(map(str, rec["mid"]))
            + "\nSource bounds: " + ", ".join(map(str, rec["bounds"])))


def source_metadata(rec):
    return {"mid": list(rec["mid"]), "bounds": list(rec["bounds"]), "conversion": rec["conversion"], "source_verified": True}


def remove_legacy_notes(rec, notes):
    """Remove only the exact two lines generated by the old importer."""
    old = source_note(rec)
    if notes == old:
        return ""
    if notes.startswith(old + "\n"):
        return notes[len(old) + 1:]
    raise ValueError("Legacy source notes changed; cannot safely remove them.")


def plan_locations(report):
    """Read-only matching by the exact prior XML identity; never match by part alone."""
    wanted = {(rec["pn"], source_key(rec)): rec for rec in report["records"]}
    legacy_notes = {(rec["pn"], source_note(rec).splitlines()[0]): key for key, rec in wanted.items()}
    existing = {}
    candidates = PartInstallation.objects.filter(Q(xml_source_id__isnull=False) | Q(name__startswith="XML reference ") | Q(notes__startswith="Unverified source XYZ midpoint: "))
    for loc in candidates.iterator():
        if loc.xml_source_id:
            key = (loc.part_id, loc.xml_source_id)
        elif loc.name.startswith("XML reference "):
            key = (loc.part_id, loc.name.removeprefix("XML reference "))
        else:
            key = legacy_notes.get((loc.part_id, loc.notes.splitlines()[0]))
        if key in wanted:
            existing.setdefault(key, []).append(loc)
    plan = []
    for key, rec in wanted.items():
        matches = existing.get(key, [])
        loc = matches[0] if len(matches) == 1 else None
        issue = ""
        if len(matches) > 1:
            status, issue = "conflict", "More than one matching XML location."
        elif loc is None:
            status = "new"
        elif (loc.coordinate_system or loc.xml_source_id) and (location_version(loc) != rec["conversion"] or (loc.xml_source_id and loc.xml_source_data.get("conversion") != rec["conversion"])):
            status, issue = "conflict", "Existing XML location uses a different coordinate system; it will not be overwritten."
        elif loc.xml_source_id and {k: v for k, v in loc.xml_source_data.items() if k != "source_verified"} != {k: v for k, v in source_metadata(rec).items() if k != "source_verified"}:
            status, issue = "conflict", "Existing XML source metadata differs from this export."
        elif not loc.xml_source_id and not (loc.notes == source_note(rec) or loc.notes.startswith(source_note(rec) + "\n")):
            status, issue = "conflict", "Existing location source notes do not match this export."
        elif not loc.xml_source_id and rec["conversion"] != CONVERSION_VERSION:
            status, issue = "conflict", "Legacy XML locations belong to the boom importer; choose Boom Parts or review the existing location."
        elif not loc.xml_source_id and (loc.sta, loc.bl, loc.wl) == ("", "", ""):
            status = "repair"
        elif loc.xml_source_id and (loc.sta, loc.bl, loc.wl) == tuple(rec["coordinates"]):
            status = "unchanged"
        else:
            status, issue = "conflict", "Existing coordinate values differ or were edited; they will not be overwritten."
        plan.append((rec, loc, status, issue))
    return plan


def preview_locations(report):
    plan = plan_locations(report)
    counts = {status: 0 for status in ("new", "repair", "unchanged", "conflict")}
    conflicts = []
    # Include all current locations for each part, not just rows in this upload.
    by_part = {}
    for loc in PartInstallation.objects.filter(part_id__in={rec["pn"] for rec, _, _, _ in plan}):
        by_part.setdefault(loc.part_id, {})[loc.pk] = (loc.name, (loc.sta, loc.bl, loc.wl), None, location_version(loc))
    for index, (rec, loc, status, _) in enumerate(plan):
        if status != "conflict":
            group = by_part.setdefault(rec["pn"], {})
            group[loc.pk if loc else ("new", index)] = (loc.name if loc else "DEFAULT", rec["coordinates"], rec, rec["conversion"])
    for group in by_part.values():
        entries = list(group.values())
        names = names_in_reference_frame([entry[1] for entry in entries], [entry[3] for entry in entries])
        for (existing, _, rec, _), name in zip(entries, names):
            if rec is not None:
                rec["location_name"] = display_name(existing, name)
                if name is None:
                    rec["location_name"] = (rec["location_name"] if rec["location_name"] != "DEFAULT" else "Review location")
    for rec, loc, status, issue in plan:
        counts[status] += 1
        rec["location_action"] = status
        rec.setdefault("location_name", "Review location")
        if issue:
            conflicts.append(f"{rec['pn']} / {source_identity(rec)}: {issue}")
    return counts, conflicts


@transaction.atomic
def import_records(report):
    if not report["records"]:
        raise ValueError("No importable records.")
    if report["errors"]:
        raise ValueError("Resolve invalid rows before importing.")
    # Repeat the plan inside the write transaction so stale previews cannot overwrite edits.
    plan = plan_locations(report)
    if any(status == "conflict" for _, _, status, _ in plan):
        raise ValueError("Existing XML location conflicts must be resolved before import.")
    counts = dict(parts=0, locations=0, repaired=0, unchanged=0, drawings=0)
    affected_parts = {}
    for rec, loc, status, _ in plan:
        part, created = Part.objects.get_or_create(part_number=rec["pn"], defaults={"description": rec["description"]})
        counts["parts"] += created
        affected_parts[part.pk] = part
        sta, bl, wl = rec["coordinates"]
        if status == "new":
            loc = PartInstallation.objects.create(part=part, name=default_location_name(rec), xml_source_id=source_key(rec),
                sta=sta, bl=bl, wl=wl, xml_source_data=source_metadata(rec))
            counts["locations"] += 1
        elif status == "repair":
            loc.sta, loc.bl, loc.wl = sta, bl, wl
            loc.notes = remove_legacy_notes(rec, loc.notes)
            loc.xml_source_id = source_key(rec)
            loc.xml_source_data = source_metadata(rec)
            if loc.name == source_identity(rec):
                loc.name = default_location_name(rec)
            loc.save(update_fields=["sta", "bl", "wl", "notes", "xml_source_id", "xml_source_data", "name"])
            counts["repaired"] += 1
        else:
            if not loc.xml_source_data.get("source_verified"):
                loc.xml_source_data = source_metadata(rec)
                loc.save(update_fields=["xml_source_data"])
            counts["unchanged"] += 1
        for dwg in rec["drawings"]:
            if not loc.drawing_refs.filter(dwg__iexact=dwg).exists():
                DrawingReference.objects.create(installation=loc, dwg=dwg, sht="", rev="")
                counts["drawings"] += 1
    for part in affected_parts.values():
        refresh_location_names(part)
    return counts
