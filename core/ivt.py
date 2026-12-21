"""Build local-viewer links from validated reference coordinates. No network calls."""
from decimal import Decimal
from urllib.parse import urlencode
from .location_names import coordinate_tuple
from .parts_xml_import import AIRPLANE_VERSION, CONVERSION_VERSION, coordinates_for_version

# Inverse of the existing provisional transform, including its scale factor.
_A, _B = Decimal("0.97806976"), Decimal("0.20827758")
_X, _Z = Decimal("1652.41655"), Decimal("136.04685")


def airplane_point(values, frame):
    point = coordinate_tuple(values)
    if point is None:
        return None
    if frame == "airplane":
        return point
    if frame != "boom":
        return None
    sta, bl, wl = point
    determinant = _A * _A + _B * _B
    return (_X + (_A * sta - _B * wl) / determinant, bl,
            _Z + (_B * sta + _A * wl) / determinant)


def locator_url(point):
    if point is None:
        return None
    # The listener protocol is based on the provided local-viewer reference file.
    xyz = ",".join(format(v, ".6f") for v in point)
    return "http://localhost:8123/?" + urlencode([
        ("Api", "LibGui.ClearArrows"), ("Api", "LibGui.DrawArrow"), ("coords", xyz),
        ("Api", "LibGui.SetView"), ("eyepos", xyz), ("lookvec", "1,0,0"), ("vertvec", "0,0,1"),
    ], safe=",")


def source_or_current(values, frame, metadata):
    version = {"airplane": AIRPLANE_VERSION, "boom": CONVERSION_VERSION}.get(frame)
    if metadata.get("conversion") == version and version and metadata.get("source_verified"):
        try:
            midpoint = metadata["mid"]
            if coordinate_tuple(values) == coordinate_tuple(coordinates_for_version(midpoint, version)):
                return coordinate_tuple(midpoint)
        except (KeyError, TypeError, ValueError, OverflowError):
            pass
    return airplane_point(values, frame)


def location_frame(location):
    return location.coordinate_system or {
        AIRPLANE_VERSION: "airplane", CONVERSION_VERSION: "boom"
    }.get(location.xml_source_data.get("conversion"), "")


def locator_for_part(location):
    frame = location_frame(location)
    return locator_url(source_or_current((location.sta, location.bl, location.wl), frame, location.xml_source_data))


def locator_for_connector(connector):
    return locator_url(source_or_current((connector.sta, connector.bl, connector.wl),
                                         connector.coordinate_system, connector.xml_source_data))
