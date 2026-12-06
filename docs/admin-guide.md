# Admin guide

This guide is for the organiser of an event. The organiser operates the server, gives API keys to players and starts the tournament.

Do all the steps on the server laptop, from the root of the repository.

This guide is written in ASD-STE100 Simplified Technical English.

## Contents

1. [Why the server uses a tunnel](#1-why-the-server-uses-a-tunnel)
2. [The event.sh commands](#2-the-eventsh-commands)
3. [Prepare the server laptop](#3-prepare-the-server-laptop)
4. [Do a rehearsal on the day before](#4-do-a-rehearsal-on-the-day-before)
5. [Procedure on the day of the event](#5-procedure-on-the-day-of-the-event)
6. [API keys and registration](#6-api-keys-and-registration)
7. [Matches without a tournament](#7-matches-without-a-tournament)
8. [Server configuration](#8-server-configuration)
9. [Fault isolation](#9-fault-isolation)
10. [Where to find the files](#10-where-to-find-the-files)

## 1. Why the server uses a tunnel

eduroam and many other campus networks stop connections between devices. Thus, the bots of the players cannot connect to `http://<your-laptop-ip>:8000`.

A Cloudflare quick tunnel gives the server a public URL: `https://….trycloudflare.com`. The tunnel uses only outgoing HTTPS on TCP port 443. It is free and does not need an account. The bots use `wss://` automatically for this URL.

The URL changes each time that the tunnel starts again.

## 2. The event.sh commands

The script `scripts/event.sh` does all the event operations with Docker Compose.

| Command | Result |
|---|---|
| `./scripts/event.sh up` | Starts the server and the tunnel. Shows the URL and the registration command. |
| `./scripts/event.sh url` | Shows the URL again. Shows a warning if the tunnel does not operate. |
| `./scripts/event.sh newurl` | Makes a new tunnel and a new URL. Keys, the lobby and the matches stay. |
| `./scripts/event.sh key NAME` | Makes a key for the player `NAME`. The key operates immediately and is written in `.env`. |
| `./scripts/event.sh rehearse [N]` | Starts N test bots that play a full tournament through the tunnel. The default is 10. |
| `./scripts/event.sh reset` | Starts the server again. Removes the tournament and the matches. Keeps all keys and the URL. |
| `./scripts/event.sh wipe` | Removes all registered keys and settings. Asks you to confirm. |
| `./scripts/event.sh logs` | Shows the server log continuously. |
| `./scripts/event.sh down` | Stops the server and the tunnel. |

The admin commands in this guide connect to `localhost:8000`. Thus, they operate also when the tunnel does not operate.

Before you use the admin commands, set this variable in each terminal:

```bash
ADMIN="Authorization: Bearer $(grep '^POKER_ADMIN_API_KEY=' .env | cut -d= -f2-)"
```

## 3. Prepare the server laptop

Do these steps one time.

1. Install Docker Desktop and start it.
2. Install the Python packages:

   ```bash
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   pip install -e .
   ```

You do not have to change a file. The command `./scripts/event.sh up` does these steps automatically:

- It makes `.env` from `exampleenv`.
- It replaces the public development keys with a private admin key (`POKER_ADMIN_API_KEY`).
- It makes the join code (`REGISTRATION_CODE`).

NOTE: In Docker, the server does not start with the public development keys. This prevents an open server if you forget a step.

## 4. Do a rehearsal on the day before

1. Start the server:

   ```bash
   ./scripts/event.sh up
   ```

2. Start the rehearsal:

   ```bash
   source venv/bin/activate
   ./scripts/event.sh rehearse
   ```

   Result: the terminal shows `status: finished  champion: …`. The logs of each bot are in `sim_logs/`.

3. Remove the test bots (`device-*`) and start again:

   ```bash
   ./scripts/event.sh wipe
   ./scripts/event.sh up
   ```

If possible, do the rehearsal on eduroam. If `up` does not show a URL, the network stops Cloudflare. Then connect the server laptop to a phone hotspot. The players can stay on eduroam.

A tournament through the tunnel takes approximately 45 seconds with 10 bots. On localhost, it takes approximately 1 second. The difference is the network time. It is much less than the turn time limit.

## 5. Procedure on the day of the event

### 5.1 Start the server

```bash
./scripts/event.sh up
```

Result: after approximately 30 seconds, the terminal shows the URL and a `curl` registration command with the join code.

### 5.2 Show the instructions to the players

Before the event, send [the player guide](player-guide.md) to the players.

Show this text on the projector. Use the URL and the code from the `up` output:

> **Get your key** (team name: letters, digits, `-`, `_`):
> ```
> curl -X POST https://<url>/v1/register -H 'Content-Type: application/json' \
>   -d '{"player_id": "YOUR-TEAM-NAME", "code": "<code>"}'
> ```
> **Join the tournament:**
> ```
> pip install git+https://github.com/404-ammar-not-found/poker_bot_infrastructure
> poker-bot my_bot.py --tournament --server-url https://<url> --api-key <your-key>
> ```

If a player cannot use `curl`, make a key for the player:

```bash
./scripts/event.sh key their-name
```

Give the player the key from the output.

### 5.3 Monitor the lobby

```bash
curl localhost:8000/v1/lobby
```

Result: a list of the bots that are connected and waiting.

Bots that have a seat at a table are not in this list. A bot keeps its connection open while it plays, but the lobby shows only the bots that wait for a seat. A bot comes back into the list when its match ends and its connection is still open.

Open the server address in a browser to see the live view. Use `http://localhost:8000` on the server laptop, or the tunnel URL on any other device. The page shows the waiting room, the live tables and the tournament bracket. The page reads public data only. It holds no keys, so anyone can open it.

CAUTION: The tournament gives seats only to bots that are connected when it starts. Wait until all the players are in the lobby.

There is no maximum number of players at the tables. The tournament makes as many tables as necessary. The registration limit is different. Refer to [API keys and registration](#6-api-keys-and-registration).

### 5.4 Start the tournament

```bash
curl -X POST localhost:8000/v1/tournament/start -H "$ADMIN" -H "Content-Type: application/json" \
  -d '{"starting_stack": 1000, "small_blind": 10, "big_blind": 20, "turn_timeout_seconds": 15, "blind_increase_every_hands": 10, "max_hands": 500}'
```

| Setting | Default | Permitted values | Description |
|---|---|---|---|
| `starting_stack` | 1000 | 1 or more | The chips for each bot at the start of each round. |
| `small_blind` | 10 | 1 or more | The small blind at the start of each table. |
| `big_blind` | 20 | More than `small_blind` | The big blind at the start of each table. |
| `turn_timeout_seconds` | 15 | 2 to 120 | The time limit for each turn. |
| `blind_increase_every_hands` | 10 | 1 or more | The blinds become two times larger after this number of hands. |
| `max_hands` | 500 | 1 or more | The maximum number of hands at a table. Then the bot with the most chips goes into the next round. |

The lobby must have a minimum of 2 bots.

When the tournament starts, the server closes the registration automatically.

How the tournament operates:

1. **Each round.** The server divides the bots across `ceil(players / 9)` tables. The tables have almost the same size. For example, 23 bots go to tables of 8, 8 and 7. All the tables play at the same time. Each table plays until one bot has all the chips.
2. **Next round.** The server puts the table winners at new tables in the same way. The rounds continue until one table remains. For example, 100 bots go to 12 tables, then 2 tables, then a final of 2 bots.
3. **Final.** The winner of the last table is the champion. With 9 bots or fewer, the first table is the final.

A round continues until its slowest table is complete.

If a bot has no websocket connection, its turn time limit is 5 seconds, not `turn_timeout_seconds`. Thus, a laptop that stopped cannot stop its table for a long time.

### 5.5 Monitor the tournament

```bash
curl -s localhost:8000/v1/tournament | python3 -m json.tool   # Rounds, table winners, champion
./scripts/event.sh logs                                         # Server log
```

The browser page from [Monitor the lobby](#53-monitor-the-lobby) also shows the live tables, the stack of every bot and the bracket. It updates every 2 seconds.

### 5.6 After the event

```bash
./scripts/event.sh down
```

The keys stay in the Docker volume. To remove them for a new event, use `./scripts/event.sh wipe`.

## 6. API keys and registration

### 6.1 The two types of key

| Key | Who uses it | Header |
|---|---|---|
| Bot key | A player | `Authorization: Bearer <key>` or `X-API-Key: <key>`. For the websocket, also the query `?api_key=<key>`. |
| Admin key | The organiser | `Authorization: Bearer <key>` or `X-Admin-Key: <key>`. |

### 6.2 Where the server keeps the keys

| Source | How to add | After a restart |
|---|---|---|
| `BOT_API_KEYS` in `.env` | `./scripts/event.sh key NAME`, or edit `.env` | The keys stay. |
| `ADMIN_API_KEYS` in `.env` | `./scripts/event.sh up`, or edit `.env` | The keys stay. |
| SQLite file on the `poker-data` volume | `POST /v1/register`, `POST /v1/admin/players`, key rotation | The keys stay. `./scripts/event.sh wipe` removes them. |

NOTE: The server writes keys to SQLite only when `POKER_DB_PATH` is set. Docker Compose sets it. Without `POKER_DB_PATH`, for example with plain `uvicorn`, the server keeps the keys only in memory. Then it loses the registered keys when it stops.

CAUTION: The SQLite file contains the keys as plain text. Do not copy the file from the server laptop.

### 6.3 Self-registration

Players get a key with `POST /v1/register`. Refer to the [player guide](player-guide.md#5-get-your-api-key-at-the-event).

- The registration operates only when `REGISTRATION_CODE` is set. If it is empty, the registration is off.
- Each name can have only one key.
- A name has 1 to 32 characters: letters, digits, `-` and `_`.
- The server closes the registration when the tournament starts.
- The default limit is 200 registered players. Only self-registered players count. Players from `event.sh key` or the admin API do not count.

To see the registration status:

```bash
curl localhost:8000/v1/admin/registration -H "$ADMIN"
```

Result: `{"open": true, "limit": 200, "registered": 12}`.

To open or close the registration, or to change the limit:

```bash
curl -X POST localhost:8000/v1/admin/registration -H "$ADMIN" \
  -H "Content-Type: application/json" -d '{"open": true, "limit": 300}'
```

You can send `open`, `limit` or both. The server keeps these settings after a restart. A setting from this command has priority over `REGISTRATION_LIMIT` in `.env`.

To change the join code:

1. Remove the value of `REGISTRATION_CODE=` in `.env`.
2. Use `./scripts/event.sh up`.

Result: the script makes a new code.

### 6.4 Manage players with the admin API

| Operation | Command |
|---|---|
| Add a player | `curl -X POST localhost:8000/v1/admin/players -H "$ADMIN" -H "Content-Type: application/json" -d '{"player_id": "NAME"}'` |
| Show all players and keys | `curl localhost:8000/v1/admin/players -H "$ADMIN"` |
| Remove a player | `curl -X DELETE localhost:8000/v1/admin/players/NAME -H "$ADMIN"` |
| Give a player a new key | `curl -X POST localhost:8000/v1/admin/players/NAME/rotate-key -H "$ADMIN" -H "Content-Type: application/json" -d '{}'` |

`POST /v1/admin/players` operates also when the registration is closed or full. If the name already has a key, the response is `"created": false`. You can supply your own key with `"api_key"` (minimum 8 characters).

When you remove a player, the server removes all keys of the player.

NOTE: `./scripts/event.sh key` writes the key to `.env`. A key from the admin API goes to SQLite. If you remove a player that has a key in `.env`, the key comes back after a restart. Also remove the key from `BOT_API_KEYS` in `.env`.

### 6.5 The Python admin SDK

The `admin_sdk` package does the same operations from Python. It reads `POKER_SERVER_URL`, `POKER_ADMIN_API_KEY` and `POKER_ADMIN_TIMEOUT_SECONDS`.

```python
from admin_sdk import AdminSDKClient, AdminSDKConfiguration

admin = AdminSDKClient(AdminSDKConfiguration.from_environment())
admin.get_lobby()
admin.start_tournament(starting_stack=1000, small_blind=10, big_blind=20)
admin.get_tournament()
```

The client also has `create_player`, `list_players`, `delete_player`, `rotate_player_key`, `get_registration` and `set_registration`.

## 7. Matches without a tournament

A match is a sequence of hands. The match continues until one player has all the chips, or until `max_hands`. The dealer button moves one seat after each hand. The server does not deal cards to players that have no chips.

### 7.1 Make and start a match

```python
from admin_sdk import AdminSDKClient, AdminSDKConfiguration
from admin_sdk.models import MatchCreationOptions

client = AdminSDKClient(AdminSDKConfiguration.from_environment())

created = client.create_match(
    MatchCreationOptions(
        player_ids=["dev-bot-1", "dev-bot-2"],
        starting_stack=1000,
        small_blind=10,
        big_blind=20,
        turn_timeout_seconds=15,
        max_hands=None,           # None: play until one player has all the chips.
        wait_for_players=True,
    )
)
client.start_match(created["match_id"])
```

Give the match ID to the players. Refer to the [player guide](player-guide.md#7-play-a-single-match).

| Setting | Default | Permitted values |
|---|---|---|
| `player_ids` | — | 2 to 23 player names |
| `starting_stack` | 1000 | 1 or more |
| `small_blind` | 10 | 1 or more |
| `big_blind` | 20 | More than `small_blind` |
| `turn_timeout_seconds` | 15 | 2 to 120 |
| `event_log_limit` | 2000 | 100 to 100000 |
| `max_hands` | None | None, or 1 or more |
| `wait_for_players` | True | True or False |
| `blind_increase_every_hands` | None | None, or 1 or more |

With `wait_for_players=True`, `start_match` only prepares the match. The response is `{"status": "waiting", "armed": true}`. The server deals the first hand when all the players have a websocket connection. Thus, the first turn does not start before a bot is ready.

To deal immediately, use `start_match(match_id, force=True)` or make the match with `wait_for_players=False`. Bots that use only HTTP polling must have this.

For more examples, refer to `examples/admin/admin_flows.py`.

### 7.2 Control a match

| Operation | HTTP request |
|---|---|
| Pause | `POST /v1/matches/{id}/pause` |
| Continue | `POST /v1/matches/{id}/resume` |
| Stop | `POST /v1/matches/{id}/end` with `{"mode": "terminate_as_is"}` or `{"mode": "refund_committed"}` |
| See all the cards | `GET /v1/matches/{id}/full-state` |
| See the admin actions | `GET /v1/matches/{id}/admin-actions` |

The mode `terminate_as_is` keeps the chips as they are. The mode `refund_committed` gives back the chips of the current hand.

If you stop a tournament table, the bot with the most chips goes into the next round.

## 8. Server configuration

The server reads these environment variables from `.env`.

| Variable | Description |
|---|---|
| `BOT_API_KEYS` | Bot keys. Format: `id:key,id:key`. |
| `ADMIN_API_KEYS` | Admin keys. Format: `id:key,id:key`. |
| `POKER_ENV` | `production` or `development`. Docker uses `production`. |
| `POKER_DB_PATH` | The SQLite file for registered keys and settings. Docker sets `/app/data/poker.db`. |
| `REGISTRATION_CODE` | The join code. If empty, self-registration is off. |
| `REGISTRATION_LIMIT` | The maximum number of self-registered players. The default is 200. |
| `POKER_ADMIN_API_KEY` | The admin key that the scripts and the admin SDK use. |
| `POKER_SERVER_URL` | The server URL that the SDKs use. |

In `production`, the server does not start in these conditions:

- `ADMIN_API_KEYS` is empty.
- A key is one of the public development keys (`admin-dev-key`, `dev-key-1`, `dev-key-2`, `dev-key-3`).

In `development`, the server uses the development keys if `BOT_API_KEYS` or `ADMIN_API_KEYS` is empty.

To start the server without the tunnel, on a network that you trust:

```bash
POKER_ENV=development docker compose up --build -d
```

To start the tunnel without Docker:

```bash
brew install cloudflared
cloudflared tunnel --protocol http2 --url http://localhost:8000
```

## 9. Fault isolation

| Problem | Action |
|---|---|
| The server does not start. The log shows `public dev keys` or `needs ADMIN_API_KEYS`. | `.env` contains the development keys. Use `./scripts/event.sh up`. It replaces them with private keys. It keeps the keys from `./scripts/event.sh key`. |
| `up` does not show a URL. | The network stops Cloudflare. Connect your laptop to a phone hotspot. |
| The players cannot connect to the URL. The tunnel log shows `Tunnel not found`. | Cloudflare stopped the quick tunnel. The tunnel does not start again automatically. Use `./scripts/event.sh newurl`. Show the new URL. The players must start their bots again with the new `--server-url`. Keys, the lobby and the matches stay. |
| Your laptop cannot open a new URL, but phones can. | macOS keeps an old "not found" result. Wait some minutes, or use `sudo killall -HUP mDNSResponder`. |
| A bot stopped or disconnected during a match. | Do nothing. The server checks or folds for the bot. If the player starts the bot again with the same key, the bot goes back to its table. |
| One table stops the round for a long time. | The blinds and `max_hands` always stop the table at some time. To stop it now, use `POST /v1/matches/{id}/end`. The bot with the most chips goes into the next round. |
| You must start the server again. | Use `./scripts/event.sh reset`. All keys stay. The URL stays. The tournament is lost. Start the tournament again. A closed registration stays closed. |
| A player must join after the start. | The registration is closed. Use `./scripts/event.sh key NAME`. Or open the registration: `curl -X POST localhost:8000/v1/admin/registration -H "$ADMIN" -H "Content-Type: application/json" -d '{"open": true}'`. |
| The players get `Registration is full`. | Remove names that are not necessary with `curl -X DELETE localhost:8000/v1/admin/players/NAME -H "$ADMIN"`. Or increase the limit with `{"limit": 300}`. |
| A key gets `401`. | Use `curl https://<url>/v1/me -H "Authorization: Bearer <key>"`. Keys stay after a restart. Thus, a `401` shows an incorrect key or a removed player. |
| Unknown persons register. | They must have the join code. Change the code. Refer to [Self-registration](#63-self-registration). |

## 10. Where to find the files

| Item | Location |
|---|---|
| Server and tunnel containers | `docker-compose.yml` (the tunnel uses the `tunnel` profile) |
| Event commands | `scripts/event.sh` |
| Keys, admin key, join code | `.env`. Do not put this file in Git. |
| Registered keys and settings | The `poker-data` Docker volume (`/app/data/poker.db`) |
| Rehearsal script | `examples/bots/remote/simulate_devices.py`. Logs are in `sim_logs/`. |
| How the code operates | [Architecture](architecture.md) |
