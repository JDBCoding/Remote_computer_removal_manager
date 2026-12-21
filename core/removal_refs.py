"""Typed request tokens for temporary mixed references; existing part tokens remain valid."""
import re
from uuid import UUID
from .models import Connector

PREFIX = "connector:"


def connector_token(connector):
    return PREFIX + str(connector.pk)


def connector_lookup(tokens):
    ids = []
    for token in tokens:
        if token.startswith(PREFIX):
            try:
                ids.append(UUID(token[len(PREFIX):]))
            except ValueError:
                continue
    return {connector_token(c): c for c in Connector.objects.filter(pk__in=ids).prefetch_related("requirements", "drawing_refs")}


def operation_key(value):
    return tuple((0, int(x)) if x.isdigit() else (1, x.casefold())
                 for x in re.split(r"([0-9]+)", value))
