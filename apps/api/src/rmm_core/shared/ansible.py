"""Validation rules for Ansible playbooks run by the agent (ADR-0012).

A playbook is a single self-contained YAML file that only targets the endpoint
itself. These checks keep it self-contained; they are not a sandbox: a playbook
runs as root, so the library, the second-person approval and the signature are
what protect the endpoint, exactly as for scripts.
"""

from __future__ import annotations

import re
from typing import Any

import yaml

MAX_PLAYBOOK_BYTES = 256 * 1024
MIN_AGENT_VERSION = "0.8.0"
DEFAULT_TIMEOUT_SECONDS = 900
MAX_TIMEOUT_SECONDS = 3600

ALLOWED_HOSTS = frozenset({"localhost", "all", "127.0.0.1"})
# Keys that load other files or ask for input: a job carries a single file.
FORBIDDEN_KEYS = frozenset(
    {
        "import_playbook",
        "ansible.builtin.import_playbook",
        "vars_prompt",
        "vars_files",
        "roles",
        "include",
        "include_tasks",
        "import_tasks",
        "include_role",
        "import_role",
        "include_vars",
        "ansible.builtin.include",
        "ansible.builtin.include_tasks",
        "ansible.builtin.import_tasks",
        "ansible.builtin.include_role",
        "ansible.builtin.import_role",
        "ansible.builtin.include_vars",
    }
)
VARIABLE_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,63}$")

# Outcome codes reported by the agent for an Ansible run.
OUTCOME_CODE_PATTERN = r"^(ok|failed|unreachable|ansible_unavailable|unsupported_os|invalid_action|timed_out)$"


class PlaybookError(ValueError):
    """The playbook is not acceptable; the message is shown to the user."""


def _hosts(value: Any) -> list[str]:
    if isinstance(value, str):
        return [h.strip() for h in value.replace(";", ",").split(",") if h.strip()]
    if isinstance(value, list) and all(isinstance(h, str) for h in value):
        return [h.strip() for h in value]
    raise PlaybookError("'hosts' debe ser un texto o una lista de textos.")


def _forbidden(node: Any) -> str | None:
    """The first forbidden key anywhere in the document, or None."""
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(key, str) and key in FORBIDDEN_KEYS:
                return key
            found = _forbidden(value)
            if found:
                return found
    elif isinstance(node, list):
        for item in node:
            found = _forbidden(item)
            if found:
                return found
    return None


def validate_playbook(body: str) -> int:
    """Check a playbook and return its number of plays."""
    if len(body.encode("utf-8")) > MAX_PLAYBOOK_BYTES:
        raise PlaybookError("El playbook supera los 256 KB.")
    try:
        doc = yaml.safe_load(body)
    except yaml.YAMLError as exc:
        raise PlaybookError(f"YAML inválido: {exc}") from exc
    if not isinstance(doc, list) or not doc:
        raise PlaybookError("Un playbook es una lista de plays.")
    for index, play in enumerate(doc, start=1):
        if not isinstance(play, dict):
            raise PlaybookError(f"El play {index} no es un objeto.")
        if "hosts" not in play:
            raise PlaybookError(f"El play {index} no indica 'hosts'.")
        bad = [h for h in _hosts(play["hosts"]) if h not in ALLOWED_HOSTS]
        if bad:
            raise PlaybookError(
                f"El play {index} apunta a {', '.join(bad)}: solo se admite el propio equipo "
                "(localhost, all o 127.0.0.1)."
            )
    key = _forbidden(doc)
    if key:
        raise PlaybookError(f"'{key}' carga otros archivos o pide datos; el playbook debe ser autocontenido.")
    return len(doc)


def validate_variables_schema(schema: dict[str, Any]) -> None:
    for name, spec in schema.items():
        if not VARIABLE_NAME.match(name):
            raise PlaybookError(f"Nombre de variable no válido: {name}")
        if not isinstance(spec, dict):
            raise PlaybookError(f"La definición de '{name}' debe ser un objeto.")
        kind = spec.get("type", "string")
        if kind not in ("string", "integer", "number", "boolean"):
            raise PlaybookError(f"Tipo no admitido para '{name}': {kind}")


_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "integer": (int,),
    "number": (int, float),
    "boolean": (bool,),
}


def validate_variables(schema: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    """Only declared variables, of the declared type; required ones present."""
    unknown = set(values) - set(schema)
    if unknown:
        raise PlaybookError(f"Variables no declaradas en el playbook: {sorted(unknown)}")
    for name, spec in schema.items():
        if name not in values:
            if spec.get("required"):
                raise PlaybookError(f"Falta la variable obligatoria '{name}'.")
            continue
        value = values[name]
        expected = _TYPES[spec.get("type", "string")]
        # bool is an int in Python: never accept it for numbers.
        if isinstance(value, bool) and bool not in expected:
            raise PlaybookError(f"'{name}' debe ser {spec.get('type', 'string')}.")
        if not isinstance(value, expected):
            raise PlaybookError(f"'{name}' debe ser {spec.get('type', 'string')}.")
        if isinstance(value, str) and len(value) > 1024:
            raise PlaybookError(f"'{name}' supera los 1024 caracteres.")
    return dict(values)
