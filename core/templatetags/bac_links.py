"""Render BAC specification references without modifying saved notes."""
import re
from urllib.parse import quote, urlsplit

from django import template
from django.conf import settings
from django.template.defaultfilters import linebreaksbr
from django.utils.html import escape, format_html
from django.utils.safestring import mark_safe

register = template.Library()

# Do not link a prefix of a longer or currently unsupported specification.
BAC_PATTERN = re.compile(r"(?<![A-Z0-9_])BAC[0-9]{4}(?:-[0-9]{1,2})?(?![A-Z0-9_-])", re.IGNORECASE | re.ASCII)


def bac_url(spec):
    """Return an HTTP(S) destination only when an explicit template is configured."""
    pattern = getattr(settings, "RM_BAC_URL_TEMPLATE", "").strip()
    if "{spec}" not in pattern or any(c.isspace() for c in pattern):
        return None
    try:
        if "{spec}" in urlsplit(pattern).netloc:
            return None
        url = pattern.replace("{spec}", quote(spec.upper(), safe=""))
        parsed = urlsplit(url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or "{" in url or "}" in url):
            return None
        return url
    except ValueError:
        return None


@register.filter
def link_bac(value):
    """Escape all note text, linking only recognized BAC tokens if configured."""
    note = str(value or "")
    pieces = []
    start = 0
    for match in BAC_PATTERN.finditer(note):
        pieces.append(escape(note[start:match.start()]))
        label = match.group()
        url = bac_url(label)
        if url:
            pieces.append(format_html('<a href="{}" target="_blank" rel="noopener noreferrer">{}</a>', url, label))
        else:
            pieces.append(escape(label))
        start = match.end()
    pieces.append(escape(note[start:]))
    # Only escaped text and anchors created by format_html are present.
    return linebreaksbr(mark_safe("".join(pieces)))
