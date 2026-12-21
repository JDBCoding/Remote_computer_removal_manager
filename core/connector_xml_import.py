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


def connector_id(point_id):
    """Strip export instance numbers and component suffixes, preserving identifier letters."""
    return re.sub(r"(?:\.[0-9]+|_(?:T|V))+$", "", point_id.strip().upper())


def analyze(raw, mode):
    if mode not in COORDINATE_MODES:
        raise ValueError("Choose Boom or Airplane.")
    mapping, rows = read_connector_rows(raw)
    groups, errors, excluded = {}, [], {}
    points = all(field in mapping for field in POINT)
    version = COORDINATE_MODES[mode]
    for i, row in enumerate(rows, 1):
        def get(field):
            n = mapping.get(field)
            return row[n].strip() if n is not None and n < len(row) else ""
        try:
            identifier = connector_id(get("id"))
            if not identifier or len(identifier) > 64:
                raise ValueError("Missing or oversized connector ID.")
            if identifier.endswith(("J", "JK")):
                excluded[identifier] = excluded.get(identifier, 0) + 1
                continue
            values = [float(get(field)) for field in (POINT if points else BOUNDS)]
            if not all(map(math.isfinite, values)):
                raise ValueError("Invalid coordinates.")
            low, high = (values, values) if points else (values[::2], values[1::2])
            if any(a > b for a, b in zip(low, high)):
                raise ValueError("Invalid coordinate bounds.")
            group = groups.get(identifier)
            if group is None:
                groups[identifier] = {"low": list(low), "high": list(high), "rows": 1}
            else:
                group["low"] = [min(a, b) for a, b in zip(group["low"], low)]
                group["high"] = [max(a, b) for a, b in zip(group["high"], high)]
                group["rows"] += 1
        except (ValueError, OverflowError) as exc:
            errors.append(f"Data row {i}: {exc}")
    records = []
    for identifier, group in groups.items():
        try:
            # Half-sums avoid overflow and give the midpoint of the complete
            # component envelope, not a point-weighted average.
            mid = [a/2 + b/2 for a, b in zip(group["low"], group["high"])]
            coordinates = coordinates_for_version(mid, version)
            records.append({"id": identifier, "coordinates": coordinates, "mode": mode,
                "meta": {"mid": mid, "conversion": version, "source_verified": True},
                "component_rows": group["rows"]})
        except (ValueError, OverflowError) as exc:
            errors.append(f"Connector {identifier}: {exc}")
    return {"records": sorted(records, key=lambda r: r["id"]), "errors": errors, "mode": mode,
            "source_rows": len(rows), "excluded_ids": sorted(excluded),
            "excluded_rows": sum(excluded.values())}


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
        c.save()
        sync_hirf(c, reference, index)
        counts["created" if created else "updated"] += 1
    return counts
