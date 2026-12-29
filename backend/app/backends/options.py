"""Checks what was chosen for a backend's option fields, before the backend sees it.

The form offers the choices, but anybody can send a request without it. Only
the kinds with something to choose are checked; ``text``, ``list`` and options
that no field names go to the backend as they came.
"""

from __future__ import annotations

import json
from typing import Any

from app.backends.base import OptionField

CHOSEN = ("choice", "choices", "switch")


def option_fields(backend: object) -> tuple[OptionField, ...]:
    """The fields a backend asks the create form for; none when it defines none."""
    return tuple(getattr(backend, "option_fields", lambda: ())())


def _shown(value: Any) -> str:
    text = json.dumps(value, default=str)
    return text if len(text) <= 60 else text[:60] + "..."


def _wrong(field: OptionField, value: Any) -> str | None:
    if field.kind == "switch":
        return None if isinstance(value, bool) else f"{field.label} is either true or false, not {_shown(value)}."
    values = [choice.value for choice in field.choices]
    offered = ", ".join(values) or "nothing at the moment"
    if field.kind == "choice":
        return None if value in values else f"{field.label} cannot be {_shown(value)}. It can be: {offered}."
    if not isinstance(value, list):
        return f"{field.label} is a list, not {_shown(value)}. It can have: {offered}."
    for one in value:
        if one not in values:
            return f"{field.label} cannot have {_shown(one)}. It can have: {offered}."
    if len(set(value)) < len(value):
        return f"{field.label} names the same choice twice."
    return None


def check_options(backend: object, managed: bool, options: dict[str, Any]) -> str | None:
    """What is wrong with ``options`` in one sentence that names the field, or None."""
    for field in option_fields(backend):
        if field.kind not in CHOSEN:
            continue
        value = options.get(field.name)
        if field.managed is not None and field.managed != managed:
            if value is not None:
                return f"{field.label} is only for {'managed agents' if field.managed else 'agents with their own code'}."
            continue
        if value is None or value == []:
            if field.required and field.kind != "switch":
                return f"{field.label} is needed."
            continue
        if wrong := _wrong(field, value):
            return wrong
    return None
