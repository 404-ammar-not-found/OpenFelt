"""SQLite persistence for API keys and registration settings."""

from __future__ import annotations

from server.key_store import KeyStore


def test_keys_and_settings_survive_reopening_the_file(tmp_path):
    path = tmp_path / "poker.db"
    store = KeyStore(str(path))
    store.add_key("k1", "alice", "register")
    store.add_key("k2", "bob", "admin")
    store.set_setting("registration_open", "false")
    store.close()

    reopened = KeyStore(str(path))
    assert reopened.load_keys() == {"k1": "alice", "k2": "bob"}
    assert reopened.get_setting("registration_open") == "false"
    assert reopened.get_setting("missing", "fallback") == "fallback"


def test_only_self_registered_names_count_toward_the_cap(tmp_path):
    store = KeyStore(str(tmp_path / "poker.db"))
    store.add_key("k1", "alice", "register")
    store.add_key("k2", "bob", "register")
    store.add_key("k3", "carol", "admin")
    assert store.count_registered() == 2


def test_remove_player_drops_every_key_of_that_player(tmp_path):
    store = KeyStore(str(tmp_path / "poker.db"))
    store.add_key("old", "alice", "register")
    store.add_key("new", "alice", "register")
    store.add_key("k3", "bob", "register")
    store.remove_player("alice")
    assert store.load_keys() == {"k3": "bob"}


def test_memory_store_needs_no_file():
    store = KeyStore(":memory:")
    store.add_key("k1", "alice", "register")
    assert store.load_keys() == {"k1": "alice"}
