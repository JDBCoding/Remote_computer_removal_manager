"""Relative installation labels; coordinates must share a validated reference frame."""
from collections import Counter
from decimal import Decimal, InvalidOperation

# Naming tolerance, not a manufacturing tolerance or a duplicate threshold.
TOLERANCE = Decimal("0.100")
AXES = (("Forward", "Aft"), ("Left", "Right"), ("Lower", "Upper"))


def coordinate_tuple(values):
    try:
        point = tuple(Decimal(str(v).strip()) for v in values)
    except (InvalidOperation, ValueError):
        return None
    return point if len(point) == 3 and all(v.is_finite() and -10**12 <= v <= 10**12 for v in point) else None


def directional_names(points, tolerance=TOLERANCE):
    """Compute unique names from the entire configuration, independent of row order.

    Each axis is grouped by proximity. Use two or three clear bands; ignore
    axes with more bands unless that leaves the layout ambiguous. Middle bands
    are omitted in compound names (e.g. Forward, Left, Aft, Right in a cross).
    None denotes an arrangement requiring review.
    """
    if len(points) == 1:
        return ["DEFAULT"]
    converted = [coordinate_tuple(p) for p in points]
    if any(p is None for p in converted):
        return [None] * len(points)
    labels = [[] for _ in points]
    for axis, (low, high) in enumerate(AXES):
        bands = []
        for i in sorted(range(len(points)), key=lambda i: converted[i][axis]):
            value = converted[i][axis]
            if not bands or value - bands[-1][0] > tolerance:
                bands.append((value, [i]))
            else:
                bands[-1][1].append(i)
        if len(bands) not in (2, 3):
            continue
        for index, (_, members) in enumerate(bands):
            word = low if index == 0 else high if index == len(bands) - 1 else "Middle"
            for i in members:
                labels[i].append(word)
    names = []
    for words in labels:
        directions = [w for w in words if w != "Middle"]
        names.append(" ".join(directions) or ("Middle" if words else None))
    counts = Counter(names)
    return [name if name and counts[name] == 1 else None for name in names]


def is_generated(name):
    name = name.upper()
    words = name.split()
    return (not name or name == "DEFAULT" or name.startswith("XML REFERENCE ")
            or all(w in {"FORWARD", "AFT", "LEFT", "RIGHT", "LOWER", "UPPER", "MIDDLE"} for w in words))


def display_name(existing, calculated):
    if calculated is not None:
        return calculated
    return "DEFAULT" if is_generated(existing) else existing


def names_in_reference_frame(points, versions):
    """Do not compare known coordinates from different reference frames."""
    if len({version for version in versions if version}) > 1:
        return [None] * len(points)
    return directional_names(points)


def location_version(location):
    from .parts_xml_import import AIRPLANE_VERSION, CONVERSION_VERSION
    return {"airplane": AIRPLANE_VERSION, "boom": CONVERSION_VERSION}.get(
        location.coordinate_system, location.xml_source_data.get("conversion"))


def refresh_location_names(part):
    """Relabel after a complete save, without changing coordinates or notes."""
    locations = list(part.installations.order_by("pk"))
    computed = names_in_reference_frame([(loc.sta, loc.bl, loc.wl) for loc in locations],
                                        [location_version(loc) for loc in locations])
    changed = []
    for loc, name in zip(locations, computed):
        from .models import uppercase_manufacturing_text
        result = uppercase_manufacturing_text(display_name(loc.name, name))
        if loc.name != result:
            loc.name = result
            changed.append(loc)
    if changed:
        type(changed[0]).objects.bulk_update(changed, ["name"])
