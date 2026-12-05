import os
from typing import Dict

DEFAULT_API_KEYS: Dict[str, str] = {
    "dev-key-1": "dev-bot-1",
    "dev-key-2": "dev-bot-2",
    "dev-key-3": "dev-bot-3",
}

DEFAULT_ADMIN_API_KEYS: Dict[str, str] = {
    "admin-dev-key": "admin-dev",
}


def _parse_key_mapping(raw_value: str) -> Dict[str, str]:
    """Parses ``id:key,id:key`` into a key -> id mapping.

    The mapping is keyed by API key because every request is authenticated
    by looking its key up. Malformed or empty pairs are skipped rather than
    rejected, so one typo in the env var does not stop the server starting.
    """
    key_mapping: Dict[str, str] = {}
    chunks = [chunk.strip() for chunk in raw_value.split(",") if chunk.strip()]
    for chunk in chunks:
        if ":" not in chunk:
            continue
        identifier, key = chunk.split(":", 1)
        identifier = identifier.strip()
        key = key.strip()
        if identifier and key:
            key_mapping[key] = identifier
    return key_mapping


def load_api_keys() -> Dict[str, str]:
    """Reads ``BOT_API_KEYS``, falling back to the dev keys.

    The dev keys also apply when the variable is set but contains no valid
    pair, so a deployment must set at least one well-formed pair to avoid
    exposing the well-known dev keys.
    """
    raw = os.getenv("BOT_API_KEYS", "").strip()
    if not raw:
        return dict(DEFAULT_API_KEYS)

    api_keys = _parse_key_mapping(raw)

    return api_keys or dict(DEFAULT_API_KEYS)


def load_admin_api_keys() -> Dict[str, str]:
    """Reads ``ADMIN_API_KEYS`` with the same fallback as ``load_api_keys``."""
    raw = os.getenv("ADMIN_API_KEYS", "").strip()
    if not raw:
        return dict(DEFAULT_ADMIN_API_KEYS)

    admin_keys = _parse_key_mapping(raw)

    return admin_keys or dict(DEFAULT_ADMIN_API_KEYS)
