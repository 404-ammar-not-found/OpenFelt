# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

The venv lives in `venv/` (not `.venv`): `source venv/bin/activate`.

```bash
pip install -r requirements.txt && pip install -e ".[dev]"   # setup
cp exampleenv .env                                            # dev keys

uvicorn --app-dir src server.run_poker_server:app --reload --port 8000      # run server
docker compose up --build -d                                  # or containerised

pytest                                  # all tests (integration ones auto-start a server on :8765)
pytest -m "not integration"             # fast unit suite
pytest tests/test_tournament.py::TestSplitting -v               # single class/test

ruff check . && ruff format --check .   # what CI runs (also: python -m compileall)
```

CI (`.github/workflows/ci.yml`) runs on every push and pull request: ruff lint, `ruff format --check`, a compile check and the whole `pytest` suite, integration tests included. Line length is 79.

`player_sdk.testing.play_local_match`, called on its own, reuses whatever server already answers on `POKER_SERVER_URL` (default `127.0.0.1:8000`), including a running Docker container, and only spawns uvicorn if none is up. The integration tests never reuse one: they always start their own server on `127.0.0.1:8765`, with a scrubbed environment so they pick up no keys from the shell or `.env`.

## Architecture

Three layers with a strict dependency direction: **SDKs → HTTP/WS → server → game**. `src/game/` has no knowledge of FastAPI or sockets.

**`src/game/`: authoritative engine, pure asyncio.**
- `GameService` (`game_service_core.py`) owns every `MatchRuntime`.
- Each runtime holds an `asyncio.Lock`. Every mutation (`submit_action`, start, pause, end) runs under it.
- Side effects leave through callbacks that the server injects (`set_event_handlers`: broadcast, direct send, connected check; `set_match_ended_handler`). This is how the engine stays transport-free.
- `action_engine`: legality and raise bounds. `bet` and `raise_to` both mean "make my street total X" and are normalised by whether a bet already stands.
- `runtime_flow`: turn and street progression. `showdown_resolver`: payouts. `turn_timeout_manager`: auto check/fold.
- `state_projection.build_public_state`: per-viewer redaction (only your own hole cards). The server must take the viewer from the request's API key, never from a client parameter; `GET /v1/matches/{id}` without a key is a spectator view.
- **Turn ids:** every turn carries a `turn_id`. Actions with a stale id are rejected. A rejected action does **not** cancel the turn timer.
- **Readiness gate:** `start_match` only arms a match. Dealing begins when every player's websocket is connected (`on_player_connected`), unless `force` or `wait_for_players=False`.
- `tournament.py`: multi-round knockout layered on `GameService`.
  - Each round splits the survivors across `ceil(n / SEATS_PER_TABLE)` even tables (9-seat target; the 23-seat deck limit `MAX_PLAYERS_PER_TABLE` is never reached).
  - Table winners are reshuffled into the next round until one table remains; a lone table is the final.
  - Blinds can escalate every N hands (`blind_increase_every_hands` setting) so tables can't stall.
  - It advances through the match-ended callback. One tournament per process, held in memory.

**`src/server/`: FastAPI adapter.**
- `GET /` serves the spectator dashboard (`static/dashboard.html`): waiting room, live tables, bracket. It polls the public endpoints only and holds no keys.
- `src/server/api/shared_runtime_dependencies.py` builds the process-wide singletons: `api_keys` (key → player_id), `admin_api_keys`, `ConnectionManager`, `GameService`, `Tournament`. It wires their callbacks together and holds the auth helpers.
- Routers in `src/server/api/routers/` are thin.
- **State is in memory, except runtime keys.** Keys come from `BOT_API_KEYS` / `ADMIN_API_KEYS` env vars (format `id:key,id:key`). With `POKER_ENV=production` (the Docker image and compose default) there is no fallback and the server refuses to start without an admin key or with any public dev key; otherwise the dev keys in `server_settings.py` apply when unset. `event.sh up` swaps the dev keys in `.env` for private ones. Keys added at runtime (`/v1/register`, `/v1/admin/players`, rotation) and the registration settings are written through to SQLite (`src/server/key_store.py`) when `POKER_DB_PATH` is set, which Docker does; unset means `:memory:`, so tests start clean. Matches and the tournament are never persisted.
- `POST /v1/register` is self-service signup. It is disabled unless `REGISTRATION_CODE` is set, closes when the tournament starts, and stops at a limit (default 200); admin control is `GET/POST /v1/admin/registration`.
- `/v1/ws` is the realtime gateway. Bots receive `your_turn`, `action`, `showdown`, `match_ended`, and in tournaments `table_assigned` / `eliminated` / `tournament_ended`.

**`src/player_sdk/`: the only package installed by `pip install` (`poker-player-sdk`).**
- Bots subclass `PokerBot` and implement `act(GameState) -> Action`. `Action` has only `fold` / `call` / `raise_to`.
- `client.translate_action` maps these to the engine's names: call → check when free, raise → bet when no bet stands.
- Entry points: `play()` (single match, all args mandatory, ignores env), `play_tournament()`, and the `poker-bot` CLI (`_run.py`, resolves `POKER_*` env vars and `.env`).
- `_ws.RealtimeBotRunner` is the websocket transport. It reconnects, recovers missed turns over HTTP, and falls back to HTTP polling in `auto` mode. An `https` server URL becomes `wss`.
- `src/player_sdk/testing` is for local harnesses. It needs the repo checkout, because it launches `src/server/`.

**`src/admin_sdk/`:** a sync HTTP client for match lifecycle, player keys, lobby and tournament.

## Events and networking

- `docker-compose.yml` has a `tunnel` profile: a Cloudflare quick tunnel that gives a public `https://*.trycloudflare.com` URL over outbound TCP 443. It exists because eduroam blocks device-to-device traffic.
- `scripts/event.sh` wraps the operations: `up`, `url`, `newurl`, `key`, `rehearse`, `reset` (keeps keys), `wipe` (deletes keys), `logs`, `down`.
- Quick tunnels can die (`Tunnel not found` in the logs) and never self-heal. `newurl` recreates only the tunnel container.
- `examples/bots/remote/simulate_devices.py` rehearses a tournament with N separate bot processes.
- Docs (ASD-STE100 Simplified Technical English): `docs/player-guide.md` (players), `docs/admin-guide.md` (organisers), `docs/architecture.md` (developers). Keep them in sync with behaviour changes to registration, the CLI, the API or the tournament.

## Conventions

- British English everywhere (`normalise`, `colour`, `behaviour`, `licence`), except names fixed by outside code: HTTP's `Authorization` header, stdlib/Pillow calls, `pyproject.toml`'s `license` key and the `LICENSE` file.

- The four packages live in `src/`, but only `player_sdk` is installed. Everything else imports them through `src/` on `sys.path`: pytest's `pythonpath`, `uvicorn --app-dir src`, and the Dockerfile copies them to `/app`.
- Examples and benchmarks put the repo root and `src/` on `sys.path` themselves (E402 is ignored there), so run them as plain scripts.
- Deliberate simplifications are marked with `# ponytail:` comments that name the limit and the upgrade path.
- The websocket protocol pairs the server and SDK from the same checkout. Change both together.
