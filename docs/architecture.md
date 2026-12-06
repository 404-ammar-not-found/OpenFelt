# Architecture

This document tells how the code operates. It is for developers who change the server, the engine or the SDKs.

This document is written in ASD-STE100 Simplified Technical English.

## Contents

1. [Overview](#1-overview)
2. [The game engine (game/)](#2-the-game-engine-game)
3. [The tournament](#3-the-tournament)
4. [The server (server/)](#4-the-server-server)
5. [HTTP and websocket API](#5-http-and-websocket-api)
6. [The player SDK (player_sdk/)](#6-the-player-sdk-player_sdk)
7. [The admin SDK (admin_sdk/)](#7-the-admin-sdk-admin_sdk)
8. [Deployment](#8-deployment)
9. [Development procedures](#9-development-procedures)
10. [Rules for the code](#10-rules-for-the-code)

## 1. Overview

The system is a no-limit Texas Hold'em server for bots. The server is the authority. It does all the rule checks, state changes and payouts. A bot can only send an action and receive the result.

The code has three layers. The dependency direction is:

```
SDKs  →  HTTP / websocket  →  server/  →  game/
```

`src/game/` does not know about FastAPI or sockets. `src/server/` connects the engine to the network.

```mermaid
flowchart LR
    subgraph Clients
        A["Admin SDK<br/>(admin_sdk)"]
        B["Player SDK<br/>(player_sdk)"]
        C["Raw HTTP / websocket"]
    end

    subgraph Server["FastAPI server (server/)"]
        R["Routers<br/>HTTP + WS /v1"]
        K["Keys<br/>env + SQLite"]
        W["ConnectionManager"]
    end

    subgraph Engine["Game engine (game/)"]
        S["GameService"]
        T["Tournament"]
        E1["action_engine"]
        E2["runtime_flow"]
        E3["showdown_resolver"]
        E4["turn_timeout_manager"]
        E5["state_projection"]
    end

    A --> R
    B --> R
    C --> R
    R --> K
    R --> S
    R --> T
    T --> S
    S --> E1
    S --> E2
    S --> E3
    S --> E4
    S --> E5
    S -. callbacks .-> W
```

| Directory | Contents |
|---|---|
| `src/game/` | The engine: rules, betting rounds, showdown, time limits, tournament. |
| `src/server/` | The FastAPI routers, the authentication, the websocket gateway, the key store. |
| `src/player_sdk/` | The bot SDK. It is the only package that `pip install` installs (`poker-player-sdk`). |
| `src/admin_sdk/` | A synchronous HTTP client for the admin operations. |
| `examples/` | Example bots, remote play, local tests, admin flows, visualisation. |
| `scripts/` | `event.sh`: the event operations. |
| `tests/` | The pytest unit tests and integration tests. |
| `benchmarks/` | Benchmarks for the engine. |

## 2. The game engine (game/)

### 2.1 GameService and MatchRuntime

`GameService` (`src/game/game_service_core.py`) owns all the matches. Each match is a `MatchRuntime` (`src/game/match_runtime.py`).

Each `MatchRuntime` has an `asyncio.Lock`. All the changes to a match occur under this lock: `submit_action`, start, pause, resume and end.

The engine does not send data to the network. It uses callbacks that the server supplies:

| Callback | Set by | Purpose |
|---|---|---|
| `broadcast_cb` | `set_event_handlers` | Sends an event to all the players of a match. |
| `direct_cb` | `set_event_handlers` | Sends an event to one player. |
| `connected_check` | `set_event_handlers` | Tells if a player has a websocket connection. |
| `match_ended_cb` | `set_match_ended_handler` | Tells the tournament that a match is complete. |

Thus, the engine has no dependency on the network.

### 2.2 The engine modules

| Module | Purpose |
|---|---|
| `action_engine.py` | Finds the legal actions and the raise limits. Validates each action. |
| `runtime_flow.py` | Moves the turn to the next player and the hand to the next betting round. Starts each new hand. Increases the blinds. |
| `showdown_resolver.py` | Calculates the main pot and the side pots. Pays the winners. |
| `turn_timeout_manager.py` | Checks or folds automatically when a time limit ends. |
| `state_projection.py` | Makes the state that each viewer can see. |
| `poker_game.py`, `poker_deck.py`, `poker_board.py`, `poker_card.py`, `player.py` | The table, the cards and the seats. |
| `poker_hand_evaluator.py` | Finds the best five-card hand from seven cards. |

### 2.3 Actions

The engine accepts these actions: `fold`, `check`, `call`, `bet`, `raise_to`.

`bet` and `raise_to` have the same meaning: "make my total bet in this betting round X". The engine normalises them. If no bet is on the table, the action is a bet. If a bet is on the table, the action is a raise.

The raise limits:

- An opening bet is a minimum of one big blind.
- A raise increases the current bet by a minimum of the previous raise, and by a minimum of one big blind.
- The maximum is all the chips of the player (all-in). An all-in is always legal.

### 2.4 Turns and turn IDs

Each turn has a `turn_id`. The `turn_id` increases by one for each new turn.

- The engine does not accept an action with an old `turn_id`.
- If the engine does not accept an action, the turn timer continues. The rejected action does not stop the timer.

The time limit for a turn is `turn_timeout_seconds`. If the player has no websocket connection, the time limit is a maximum of 5 seconds (`DISCONNECTED_TURN_SECONDS`). Thus, a disconnected bot cannot stop a table for a long time.

When the time limit ends, the engine checks for the player. If a check is not legal, the engine folds for the player.

### 2.5 Hands and matches

A match is a sequence of hands:

1. The engine starts a hand. It moves the dealer button, puts in the blinds and deals the cards.
2. The players act in the betting rounds: `preflop`, `flop`, `turn`, `river`.
3. If more than one player is in the hand at the end, the showdown resolver pays the pots.
4. A player with no chips is eliminated. The engine does not deal cards to this player again.
5. The match ends when one player has all the chips, or when `max_hands` is reached.

If `blind_increase_every_hands` is set, the blinds become two times larger after each N hands.

### 2.6 Pots and showdown

`build_pots` divides the chips of the hand into a main pot and side pots. A player that is all-in can win only the pots to which the player added chips.

The best hand among the eligible players wins each pot. If two or more hands are equal, they divide the pot. An odd chip goes to the first winner to the left of the button.

The `showdown` event shows the board, the name of each hand and the winnings. It does not show the hole cards.

### 2.7 State projection

`build_public_state` makes the state for one viewer. It shows only the hole cards of the viewer.

CAUTION: The server must take the viewer from the API key of the request. Never take the viewer from a client parameter. If a client can select the viewer, a bot can see the cards of other players.

`GET /v1/matches/{id}` without a key gives the spectator view. The spectator view shows no hole cards.

### 2.8 Readiness gate

`start_match` only prepares (arms) a match. The engine deals the first hand when all the players have a websocket connection (`on_player_connected`).

These conditions start the deal immediately:

- `start_match(..., force=True)`.
- The match has `wait_for_players=False`.

### 2.9 Limits

| Limit | Value | Reason |
|---|---|---|
| `MAX_PLAYERS_PER_TABLE` | 23 | 23 players × 2 hole cards + 5 board cards = 51 cards. The deck has 52 cards. |
| Minimum players in a match | 2 | |
| `turn_timeout_seconds` | 2 to 120 | |

## 3. The tournament

`src/game/tournament.py` makes a knockout tournament from `GameService` matches.

1. `start` receives the bots in the lobby. The lobby must have a minimum of 2 bots.
2. `split_into_tables` puts the bots at `ceil(n / SEATS_PER_TABLE)` tables. `SEATS_PER_TABLE` is 9. The sizes of the tables differ by a maximum of one.
3. All the tables play at the same time.
4. When a table is complete, `on_match_ended` records its winner. The `match_ended` callback of `GameService` calls `on_match_ended`.
5. When all the tables of a round are complete, the winners go into a new round.
6. When only one table remains, that table is the final. Its winner is the champion.

If a table ends because of `max_hands` or because the admin ended it, the player with the most chips wins the table. If two players have the same number of chips, the first seat wins.

In a tournament, `blind_increase_every_hands` and `max_hands` must have values. Thus, each table ends at some time.

The tournament sends these events: `table_assigned`, `eliminated` and `tournament_ended`.

If a bot connects again, `resync_event` sends the bot its current table or its elimination.

Limits:

- There is one tournament for each server process.
- The tournament is in memory only. A server restart removes it.

## 4. The server (server/)

### 4.1 The shared objects

`src/server/api/shared_runtime_dependencies.py` makes the objects that all the routers use:

| Object | Purpose |
|---|---|
| `api_keys` | Bot key → player ID. |
| `admin_api_keys` | Admin key → admin ID. |
| `key_store` | The SQLite store for runtime keys and settings (`src/server/key_store.py`). |
| `connections` | The `ConnectionManager`: the websocket of each player. |
| `games` | The `GameService`. |
| `tournament` | The `Tournament`. |

This module also connects the callbacks of `games` to `connections` and `tournament`. It also contains the authentication helpers `require_player_id` and `require_admin_id`.

The routers in `src/server/api/routers/` are thin. They validate the request, call the engine and return the result.

### 4.2 Keys and authentication

The server gets keys from these sources:

1. `BOT_API_KEYS` and `ADMIN_API_KEYS` (format `id:key,id:key`), in `src/server/server_settings.py`.
2. The SQLite key store. It contains keys from `/v1/register`, `/v1/admin/players` and key rotation.

The server keeps all the keys in a dictionary in memory. Each change to a runtime key also goes to SQLite. Thus, the authentication does not read the database.

| `POKER_DB_PATH` | Result |
|---|---|
| Set (Docker: `/app/data/poker.db`) | Runtime keys and registration settings stay after a restart. |
| Not set | The store is `:memory:`. Each start is clean. The tests use this. |

The matches and the tournament are never kept after a restart.

With `POKER_ENV=production`, `check_production_keys` stops the start of the server if:

- There is no admin key.
- A key is one of the public development keys.

In development, the server uses the development keys from `server_settings.py` if the variables are empty.

A request supplies the key in one of these ways:

- The `Authorization: Bearer <key>` header.
- The `X-API-Key` header (bot) or the `X-Admin-Key` header (admin).
- For the websocket, the query `?api_key=<key>`. Many websocket clients cannot set headers.

### 4.3 Self-registration

`POST /v1/register` (`src/server/api/routers/bot_registry_routes.py`) gives a key to a new player. The steps are:

1. If `REGISTRATION_CODE` is not set, the server stops with `403`.
2. The server compares the code. It uses a constant-time comparison. It does this step before it reads any state.
3. If the registration is closed or full, the server stops with `403`.
4. If the name has a key, the server stops with `409`.
5. The server makes a key and keeps it.

The limit counts only keys with the source `register`. `POST /v1/tournament/start` closes the registration.

## 5. HTTP and websocket API

All the paths start with `/v1`, except `/health`.

### 5.1 HTTP

| Method and path | Key | Purpose |
|---|---|---|
| `GET /health` | None | Returns `{"ok": true}`. |
| `GET /v1/me` | Bot | Returns the player ID of the key. |
| `GET /v1/bots` | None | Lists the player IDs. |
| `POST /v1/register` | Join code | Self-registration. |
| `GET /v1/matches` | None | Lists the matches. |
| `POST /v1/matches` | Admin | Makes a match. |
| `POST /v1/matches/{id}/start` | Admin | Arms or starts a match. Query `force=true` deals immediately. |
| `GET /v1/matches/{id}` | Bot or none | The state for the viewer. Without a key: spectator view. An unknown key gets `401`. |
| `GET /v1/matches/{id}/events` | None | The event log. Query `offset` and `limit` (maximum 1000). |
| `POST /v1/matches/{id}/actions/self` | Bot | Sends an action: `{"action", "amount", "turn_id"}`. |
| `POST /v1/matches/{id}/pause` | Admin | Pauses a match. |
| `POST /v1/matches/{id}/resume` | Admin | Continues a match. |
| `POST /v1/matches/{id}/end` | Admin | Ends a match. Mode `terminate_as_is` or `refund_committed`. |
| `GET /v1/matches/{id}/full-state` | Admin | The state with all the hole cards. |
| `GET /v1/matches/{id}/admin-actions` | Admin | The admin actions on the match. |
| `GET /v1/lobby` | None | The connected bots with a valid key that have no seat at a table. |
| `GET /v1/tournament` | None | The rounds, the tables, the winners and the champion. |
| `POST /v1/tournament/start` | Admin | Starts the tournament with the bots in the lobby. |
| `GET /v1/admin/registration` | Admin | Registration status. |
| `POST /v1/admin/registration` | Admin | Sets `open` and `limit`. |
| `GET /v1/admin/players` | Admin | Lists players and keys. |
| `POST /v1/admin/players` | Admin | Adds a player. |
| `DELETE /v1/admin/players/{id}` | Admin | Removes a player and all its keys. |
| `POST /v1/admin/players/{id}/rotate-key` | Admin | Replaces the keys of a player. |

FastAPI shows the full schema at `/docs`.

### 5.2 Websocket

Connect to `/v1/ws` with a bot key. If the key is not valid, the server closes the connection with code `4401`. If a second connection uses the same key, the server closes the older connection with code `4409`. The SDK then stops and does not reconnect, so two copies of one bot do not disconnect each other again and again.

Messages from the server:

| `type` | When |
|---|---|
| `connected` | After the connection. Contains `player_id`. |
| `table_assigned` | The tournament puts the bot at a table. Contains the round and the `match_id`. |
| `match_started` | The first hand starts. |
| `your_turn` | It is the turn of the bot. Contains `turn_id` and `state` with `legal_actions`, `min_raise_to` and `max_raise_to`. |
| `action` | A player did an action. |
| `timeout` | A time limit ended. |
| `showdown` | The hand is complete. Contains `results`, `board` and `pots`. |
| `match_paused`, `match_resumed` | The admin paused or continued the match. |
| `match_ended` | The match is complete. |
| `eliminated` | The bot is out of the tournament. |
| `tournament_ended` | The tournament is complete. Contains the champion. |
| `error` | The server did not accept a message. |

Message from the bot:

```json
{"type": "action", "match_id": "…", "action": "raise_to", "amount": 60, "turn_id": 3}
```

If the message is JSON with an incorrect shape, or the action is not legal, the server sends `error` and continues. If the message is not JSON, the server closes the connection. The SDK then connects again.

CAUTION: The websocket protocol of the server and the SDK must come from the same checkout. If you change one, change the other.

## 6. The player SDK (player_sdk/)

| Item | Purpose |
|---|---|
| `bot_interface.PokerBot` | The base class. A bot writes `act(GameState) -> Action`. |
| `models.Action` | `fold`, `call` and `raise_to` only. |
| `models.GameState` | The state that the bot receives, with helper properties. |
| `client.translate_action` | Changes `Action` to the engine actions. `call` becomes `check` if there is no bet to match. `raise_to` becomes `bet` if no bet is on the table. |
| `_run.play` | Plays one match. All the arguments are necessary. It does not read environment variables. |
| `_run.play_tournament` | Joins the tournament lobby and plays until the bot is eliminated or the tournament ends. |
| `_run.main` | The `poker-bot` command. It reads the `POKER_*` environment variables and `.env`. |
| `_ws.RealtimeBotRunner` | The websocket transport. |
| `testing.play_local_match` | Plays a local match. It needs the repository, because it starts `src/server/`. |

`RealtimeBotRunner` does these operations:

- It changes an `https` URL to `wss`.
- If the connection stops, it connects again after a delay.
- While it waits, it examines the state over HTTP at intervals. Thus, it finds turns that it did not receive.
- In `auto` mode, if the websocket fails, it uses HTTP polling.

`play_local_match` and the integration tests use the server at `POKER_SERVER_URL` (default `127.0.0.1:8000`) if it operates. A Docker container is also satisfactory. If no server operates, they start `uvicorn`.

## 7. The admin SDK (admin_sdk/)

`AdminSDKClient` is a synchronous HTTP client. `AdminSDKConfiguration.from_environment()` reads `POKER_SERVER_URL`, `POKER_ADMIN_API_KEY` and `POKER_ADMIN_TIMEOUT_SECONDS`.

The client has methods for the match operations, the player keys, the registration, the lobby and the tournament. Each method can use a different admin key with `api_key_being_used`.

For examples, refer to `examples/admin/admin_flows.py`.

## 8. Deployment

| File | Purpose |
|---|---|
| `Dockerfile` | The image contains only `src/server/` and `src/game/`. It sets `POKER_ENV=production`. It has a health check on `/health`. |
| `docker-compose.yml` | The `poker-server` service, with `POKER_DB_PATH` on the `poker-data` volume. The `tunnel` profile adds a Cloudflare quick tunnel. |
| `scripts/event.sh` | The event commands. Refer to the [admin guide](admin-guide.md#2-the-eventsh-commands). |

The tunnel uses `--protocol http2`. This uses only TCP port 443. Campus networks often stop QUIC (UDP 7844).

A quick tunnel can stop (`Tunnel not found` in the log). It does not start again by itself. `./scripts/event.sh newurl` makes the tunnel container again.

## 9. Development procedures

### 9.1 Install

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
pip install -e ".[dev]"
cp exampleenv .env
```

The file `exampleenv` contains development keys: `admin-dev-key` and `dev-key-1` to `dev-key-3`.

### 9.2 Start the server

```bash
uvicorn --app-dir src server.run_poker_server:app --reload --port 8000
curl http://127.0.0.1:8000/health
```

Or with Docker, on your own computer:

```bash
POKER_ENV=development docker compose up --build -d
```

### 9.3 Play a local game

```bash
python examples/bots/testing/run_local_test_match.py         # Two bots, one command.

python examples/admin/admin_flows.py single                   # Shows the match_id.
POKER_API_KEY=dev-key-1 POKER_MATCH_ID=<match-id> python examples/bots/remote/run_remote_bot.py
POKER_API_KEY=dev-key-2 POKER_MATCH_ID=<match-id> python examples/bots/remote/run_remote_bot.py
```

To do a tournament rehearsal with N separate bot processes:

```bash
POKER_SERVER_URL=http://127.0.0.1:8000 python examples/bots/remote/simulate_devices.py --bots 10
```

### 9.4 Tests and checks

```bash
pytest                                     # All tests. Integration tests start a server on :8000.
pytest -m "not integration"                # Fast unit tests.
pytest tests/test_tournament.py -v         # One file.
ruff check . && ruff format --check .      # Lint and format.
```

CI (`.github/workflows/ci.yml`) runs on each push and each pull request. It does `ruff check`, `ruff format --check`, a compile check and all of `pytest`, with the integration tests.

### 9.5 Benchmarks

```bash
python benchmarks/run_benchmarks.py
python benchmarks/run_benchmarks.py --only showdown_evaluator_7card
python benchmarks/run_benchmarks.py --json-output benchmarks/latest.json
```

### 9.6 Demo GIF

```bash
pip install pillow
python examples/visualisation/capture_demo_hand.py
python examples/visualisation/render_demo_gif.py
```

## 10. Rules for the code

- The maximum line length is 79 characters.
- Use British English (`normalise`, `colour`, `behaviour`, `licence`). Names from external code are an exception, for example the `Authorization` header and the `license` key in `pyproject.toml`.
- Examples and benchmarks set `sys.path` themselves. Start them from the root of the repository as scripts.
- A `# ponytail:` comment marks a known simplification. It tells the limit and how to improve it.
- If you change the registration, the CLI or the tournament, also change the [player guide](player-guide.md) and the [admin guide](admin-guide.md).
