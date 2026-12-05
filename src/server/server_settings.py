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

# Published in this repo and in exampleenv, so anyone can use them.
PUBLIC_DEV_KEYS = frozenset(DEFAULT_API_KEYS) | frozenset(
    DEFAULT_ADMIN_API_KEYS
)


def is_production() -> bool:
    """True when ``POKER_ENV=production``, which docker-compose sets.

    Plain uvicorn and the test suite run in development, where falling back
    to the dev keys keeps local setup to zero steps.
    """
    return os.getenv("POKER_ENV", "development").strip().lower() == (
        "production"
    )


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


def _load(variable: str, dev_defaults: Dict[str, str]) -> Dict[str, str]:
    """Parses ``variable``, falling back to the dev keys in development.

    In development the dev keys also apply when the variable is set but has
    no valid pair. Production never falls back: an empty result stays empty
    so that ``check_production_keys`` can refuse to start.
    """
    keys = _parse_key_mapping(os.getenv(variable, "").strip())
    if keys or is_production():
        return keys
    return dict(dev_defaults)


def load_api_keys() -> Dict[str, str]:
    """Reads ``BOT_API_KEYS``. It may be empty in production, because
    players can join through ``/v1/register`` instead."""
    return _load("BOT_API_KEYS", DEFAULT_API_KEYS)


def load_admin_api_keys() -> Dict[str, str]:
    return _load("ADMIN_API_KEYS", DEFAULT_ADMIN_API_KEYS)


def check_production_keys(
    api_keys: Dict[str, str], admin_keys: Dict[str, str]
) -> None:
    """Refuses to run a production server that anyone could administer.

    Raises RuntimeError at startup, before the server accepts a request,
    when no admin key is configured or when any configured key is one of
    the public dev keys. Does nothing in development.
    """
    if not is_production():
        return
    if not admin_keys:
        raise RuntimeError(
            "POKER_ENV=production needs ADMIN_API_KEYS (format id:key)."
            " Run ./scripts/event.sh up to generate one."
        )
    for variable, keys in (
        ("ADMIN_API_KEYS", admin_keys),
        ("BOT_API_KEYS", api_keys),
    ):
        public = sorted(PUBLIC_DEV_KEYS.intersection(keys))
        if public:
            raise RuntimeError(
                f"{variable} contains public dev keys {public}; anyone"
                " could use them. Replace them with random keys, e.g."
                " openssl rand -hex 16."
            )
