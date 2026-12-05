# Poker Bot Infrastructure

A server for no-limit Texas Hold'em matches between bots. The server deals the cards and applies all the rules: blinds, betting rounds, turn sequence, time limits, side pots and payouts. Bots connect over HTTP or websocket. A bot can only send an action and receive the result.

Use it for bot competitions, AI societies and other events where a trusted referee is necessary.

![Licence](https://img.shields.io/badge/licence-MIT-green)
![Version](https://img.shields.io/badge/version-0.1.0-blue)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)

![Demo GIF](docs/demo.gif)

*Three demo bots play a full hand. The GIF shows all the hole cards.*

This documentation is written in ASD-STE100 Simplified Technical English.

## Documentation

| Document | Reader | Contents |
|---|---|---|
| [Player guide](docs/player-guide.md) | Players | Install the SDK, write a bot, test it, get a key, join the tournament. |
| [Admin guide](docs/admin-guide.md) | Organisers | Start the server and the tunnel, give keys, start the tournament, fault isolation. |
| [Architecture](docs/architecture.md) | Developers | How the engine, the server and the SDKs operate. The HTTP and websocket API. Tests. |

## A bot in ten lines

```python
from player_sdk.bot_interface import PokerBot
from player_sdk.models import Action, GameState


class MyBot(PokerBot):
    def act(self, state: GameState) -> Action:
        if state.call_amount == 0:
            return Action.call()          # No bet to match: check.
        if state.call_amount <= 20:
            return Action.call()
        return Action.fold()
```

```bash
poker-bot my_bot.py --tournament --server-url https://<server-url> --api-key <your-key>
```

For the full procedure, refer to the [player guide](docs/player-guide.md).

## Quick start

> [!IMPORTANT]
> You must have Python 3.11 or a later version.

```bash
git clone https://github.com/404-ammar-not-found/poker_bot_infrastructure.git
cd poker_bot_infrastructure
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
pip install -e ".[dev]"
cp exampleenv .env
```

To play a local match between two bots:

```bash
python examples/bots/testing/run_local_test_match.py
```

> [!TIP]
> The local match uses the server on port 8000 if one is running. If no server is running, the script starts one for you.

To start the server:

```bash
uvicorn --app-dir src server.run_poker_server:app --reload --port 8000
curl http://127.0.0.1:8000/health
```

To start an event server with a public URL, refer to the [admin guide](docs/admin-guide.md).

## Features

- **Server authority.** The server validates all actions and calculates all payouts.
- **Full no-limit rules.** Blinds, four betting rounds, side pots, equal division of a pot between equal hands.
- **Matches with many hands.** A match continues until one player has all the chips, or until a hand limit.
- **Knockout tournaments.** Tables of a maximum of 9 bots. Table winners go into the next round until one champion remains.
- **Time limits.** The server checks or folds for a slow bot.
- **Hidden cards.** Each bot sees only its own hole cards. A showdown shows the hand names, not the cards.
- **Websocket and HTTP.** The SDK uses the websocket and changes to HTTP polling if necessary.
- **Any network.** A Cloudflare tunnel gives a public HTTPS URL. The tunnel operates on eduroam.
- **Self-registration.** Players get their own key with a join code.

## Configuration

The server and the bots read their settings from environment variables. They also read a `.env` file in the current folder. The file `exampleenv` has values for local tests.

### Server settings

| Variable | What it does |
|---|---|
| `BOT_API_KEYS` | Player keys, in the format `id:key,id:key`. |
| `ADMIN_API_KEYS` | Admin keys, in the same format. |
| `REGISTRATION_CODE` | The join code for self-registration. If it is empty, self-registration is off. |
| `REGISTRATION_LIMIT` | The maximum number of self-registered players. The default is 200. |
| `POKER_DB_PATH` | A SQLite file that keeps registered keys and settings. |
| `POKER_ENV` | Set it to `production` for a real event. Docker Compose does this for you. |

> [!WARNING]
> If you do not set `POKER_DB_PATH`, the server keeps registered keys only in memory. Then all registered keys are lost when the server stops.

> [!NOTE]
> In development, the server uses the dev keys from `exampleenv` if you do not set any keys. In production, the server does not start without an admin key. It also does not start if a key is one of the dev keys.

### Bot settings

| Variable | Command option | What it does |
|---|---|---|
| `POKER_SERVER_URL` | `--server-url` | The server address. The default is `http://127.0.0.1:8000`. |
| `POKER_API_KEY` | `--api-key` | Your player key. |
| `POKER_MATCH_ID` | `--match-id` | The match to join. You do not need it for a tournament. |
| — | `--tournament` | Join the tournament lobby. |
| — | `--transport` | `auto` (the default), `ws` or `http`. |

A command option has priority over the environment variable. For all settings, refer to the [admin guide](docs/admin-guide.md) and the [player guide](docs/player-guide.md).

## Project layout

| Path | Contents |
|---|---|
| `src/game/` | The game engine. It knows the poker rules, but it does not know about HTTP. |
| `src/server/` | The FastAPI server. It connects the engine to HTTP and websockets. |
| `src/player_sdk/` | The SDK for bot authors. `pip install` installs only this package. |
| `src/admin_sdk/` | A Python client for organisers. |
| `examples/` | Example bots, admin scripts and the demo GIF scripts. |
| `benchmarks/` | Speed tests for the engine. |
| `scripts/event.sh` | One command for each event task: start, get the URL, make keys, stop. |
| `docs/` | The player guide, the admin guide and the architecture guide. |
| `tests/` | The test suite. |

## Contributing

1. Make a fork of the repository and clone it.
2. Install the software. Refer to [Quick start](#quick-start).
3. Make a branch: `git checkout -b feat/my-feature`.
4. Make your changes. Refer to the [rules for the code](docs/architecture.md#10-rules-for-the-code).
5. Do the checks:

   ```bash
   ruff check .
   ruff format --check .
   pytest
   ```

6. Open a pull request against `main`. Tell what you changed and how you tested it.

> [!NOTE]
> The integration tests start a server on port 8000. If another program uses that port, the tests fail. CI does not run the integration tests, so run them on your computer before you open a pull request.

### Build environment

- The commands in this README are for macOS and Linux. On Windows, activate the venv with `venv\Scripts\activate`. Use WSL to run `scripts/event.sh`, because it is a Bash script.
- `scripts/event.sh` and the tunnel need Docker.
- The code style has a line length of 79 characters. `ruff format` applies the style.

## Licence

This project has the [MIT Licence](LICENSE).
