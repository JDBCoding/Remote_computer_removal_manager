"""SpreadsheetML connector import; intentionally separate from the part importer."""
import math
import re
import xml.etree.ElementTree as ET
from django.db import transaction
from .models import Connector, HIRFReference
from .hirf import index_pages, sync_hirf
from .parts_xml_import import NS, MAX_BYTES, COORDINATE_MODES, coordinates_for_version, _table_rows

ALIASES = {
    "id": ("connector id", "connector number", "connector", "point id", "equip"),
    "x": ("x", "x coord", "x coordinate"), "y": ("y", "y coord", "y coordinate"), "z": ("z", "z coord", "z coordinate"),
    "xmin": ("x min",), "xmax": ("x max",), "ymin": ("y min",), "ymax": ("y max",), "zmin": ("z min",), "zmax": ("z max",),
    "mate": ("m/w", "mw", "mates with", "mating part number"),
    "drawing": ("drawing", "drawing number", "dwg"),
    "sheet": ("sheet", "sht"), "revision": ("revision", "rev"),
}
POINT, BOUNDS = ("x", "y", "z"), ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")


def norm(value):
    return " ".join(re.sub(r"[-_]", " ", value.strip().lower()).split())


def map_headers(headers):
    fields = {}
    for field, aliases in ALIASES.items():
        matches = [i for i, header in enumerate(headers) if norm(header) in aliases]
        if len(matches) == 1:
            fields[field] = matches[0]
        elif len(matches) > 1:
            raise ValueError(f"Ambiguous column for {field}.")
    return fields


def read_connector_rows(raw):
    if len(raw) > MAX_BYTES or re.search(br"<!\s*(DOCTYPE|ENTITY)", raw.replace(b"\x00", b""), re.I):
        raise ValueError("File exceeds the size limit or contains unsupported XML declarations.")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError("Invalid XML.") from exc
    if root.tag != NS + "Workbook":
        raise ValueError("Expected a SpreadsheetML Workbook.")
    candidates = []
    for table in root.findall(f"{NS}Worksheet/{NS}Table"):
        rows = _table_rows(table)
        for pos, headers in enumerate(rows[:30]):
            try:
                mapping = map_headers(headers)
            except ValueError:
                continue
            if "id" in mapping and (all(f in mapping for f in POINT) or all(f in mapping for f in BOUNDS)):
                candidates.append((mapping, rows[pos+1:]))
                break
    if len(candidates) != 1:
        raise ValueError("Expected one worksheet with a connector ID and XYZ point or XYZ min/max headers.")
    mapping, rows = candidates[0]
    if all(f in mapping for f in POINT) and all(f in mapping for f in BOUNDS):
        raise ValueError("Both point and bounds columns found. Resolve the ambiguous coordinate source.")
    return mapping, rows


def analyze(raw, mode):
    if mode not in COORDINATE_MODES:
        raise ValueError("Choose Boom or Airplane.")
    mapping, rows = read_connector_rows(raw)
    records, errors = {}, []
    for i, row in enumerate(rows, 1):
        def get(field):
            n = mapping.get(field)
            return row[n].strip() if n is not None and n < len(row) else ""
        try:
            identifier = get("id").upper()
            if not identifier or len(identifier) > 64:
                raise ValueError("Missing or oversized connector ID.")
            points = all(field in mapping for field in POINT)
            values = [float(get(field)) for field in (POINT if points else BOUNDS)]
            if not all(map(math.isfinite, values)):
                raise ValueError("Invalid coordinates.")
            if not points and any(values[j] > values[j+1] for j in (0, 2, 4)):
                raise ValueError("Invalid coordinate bounds.")
            mid = tuple(values) if points else tuple(values[j]/2 + values[j+1]/2 for j in (0, 2, 4))
            version = COORDINATE_MODES[mode]
            coordinates = coordinates_for_version(mid, version)
            mate = get("mate").upper()
            drawing = (get("drawing").upper(), get("sheet"), get("revision"))
            if len(mate) > 64 or any(len(v) > limit for v, limit in zip(drawing, (50,20,20))):
                raise ValueError("Oversized mating part or drawing field.")
            rec = records.setdefault(identifier, {"id": identifier, "coordinates": coordinates, "mode": mode,
                "meta": {"mid": list(mid), "conversion": version, "source_verified": True}, "mate": mate, "drawings": set()})
            if rec["meta"]["mid"] != list(mid) or (rec["mate"] and mate and rec["mate"] != mate):
                raise ValueError("Duplicate connector ID has conflicting coordinates or mating part.")
            if mate:
                rec["mate"] = mate
            if drawing[0]:
                rec["drawings"].add(drawing)
        except (ValueError, OverflowError) as exc:
            errors.append(f"Data row {i}: {exc}")
    return {"records": list(records.values()), "errors": errors, "mode": mode}


@transaction.atomic
def import_records(report):
    if report["errors"] or not report["records"]:
        raise ValueError("Resolve import errors before confirming.")
    counts = {"created": 0, "updated": 0}
    reference = HIRFReference.objects.defer("pdf_data").filter(pk=report["mode"]).first()
    index = index_pages(reference.pages) if reference else None
    for record in report["records"]:
        c, created = Connector.objects.get_or_create(connector_id=record["id"], defaults={
            "coordinate_system": record["mode"], "sta": record["coordinates"][0], "bl": record["coordinates"][1], "wl": record["coordinates"][2],
        })
        c.coordinate_system = record["mode"]
        c.sta, c.bl, c.wl = record["coordinates"]
        c.xml_source_data = record["meta"]
        if record["mate"]:  # Missing or blank source values never erase manual M/W.
            c.mating_part_number = record["mate"]
        c.save()
        for dwg, sht, rev in record["drawings"]:
            if not c.drawing_refs.filter(dwg__iexact=dwg, sht=sht, rev=rev).exists():
                c.drawing_refs.create(dwg=dwg, sht=sht, rev=rev)
        sync_hirf(c, reference, index)
        counts["created" if created else "updated"] += 1
    return counts
