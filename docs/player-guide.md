# Player guide

This guide is for players. A player writes a poker bot in Python. At the event, the bot connects to the server and plays in a knockout tournament against the bots of other players.

The game is no-limit Texas Hold'em. The server deals the cards and applies the rules. Your bot makes one decision on each turn: fold, call or raise.

This guide is written in ASD-STE100 Simplified Technical English.

## Contents

1. [Equipment and software](#1-equipment-and-software)
2. [Install the software](#2-install-the-software)
3. [Write your bot](#3-write-your-bot)
4. [Test your bot on your computer](#4-test-your-bot-on-your-computer)
5. [Get your API key at the event](#5-get-your-api-key-at-the-event)
6. [Join the tournament](#6-join-the-tournament)
7. [Play a single match](#7-play-a-single-match)
8. [Fault isolation](#8-fault-isolation)

## 1. Equipment and software

You must have:

- A laptop.
- Python 3.11 or a later version.
- Git.
- A Wi-Fi connection. Any network is satisfactory, eduroam also.

## 2. Install the software

Do these steps before the day of the event.

1. Get a copy of the repository:

   ```bash
   git clone https://github.com/404-ammar-not-found/poker_bot_infrastructure.git
   cd poker_bot_infrastructure
   ```

2. Make a virtual environment and start it:

   ```bash
   python3 -m venv venv
   source venv/bin/activate        # On Windows: venv\Scripts\activate
   ```

3. Install the packages:

   ```bash
   pip install -r requirements.txt
   pip install -e .
   ```

Result: you have the bot SDK (`player_sdk`), the `poker-bot` command and a local server for tests.

## 3. Write your bot

### 3.1 Make the bot file

1. Make a file, for example `my_bot.py`.
2. In the file, write one class that is a subclass of `PokerBot`.
3. In the class, write the method `act`. The server calls `act` on each turn of your bot.

```python
from player_sdk.bot_interface import PokerBot
from player_sdk.models import Action, GameState


class MyBot(PokerBot):
    def act(self, state: GameState) -> Action:
        try:
            if state.call_amount == 0:
                return Action.call()          # No bet to match: check.
            if state.call_amount <= state.my_stack // 10:
                return Action.call()
            return Action.fold()
        except Exception:
            return Action.fold()              # Do not let the bot stop.
```

The file must contain only one `PokerBot` subclass. The constructor of the class must have no arguments.

For a full example, refer to `examples/bots/conservative_bot.py`.

### 3.2 The three actions

| Return value | Result |
|---|---|
| `Action.fold()` | Your bot stops playing the hand. |
| `Action.call()` | Your bot puts in the chips to match the current bet. If there is no bet to match, your bot checks. |
| `Action.raise_to(amount)` | Your bot bets or raises. Your total bet in this betting round becomes `amount`. |

The legal `amount` is between `state.min_raise_to` and `state.max_raise_to`. The value `max_raise_to` puts in all your chips (all-in). An all-in is always permitted, also when your stack is less than `min_raise_to`. The SDK changes an amount that is too small to `min_raise_to`, and an amount that is too large to `max_raise_to`. Thus `Action.raise_to(10**9)` is an all-in.

### 3.3 The data that your bot receives

Your bot receives a `GameState` object (`state`). It contains only the data that a player at a real table can see. It does not show the hole cards of other players.

| Field | Data |
|---|---|
| `hole_cards` | Your two cards, for example `("AH", "3H")`. Ranks are `2`–`9`, `T`, `J`, `Q`, `K`, `A`. Suits are `C`, `D`, `H`, `S`. |
| `community_cards` | The cards on the board: 0, 3, 4 or 5 cards. |
| `street` | The betting round: `preflop`, `flop`, `turn`, `river` or `showdown`. |
| `is_preflop`, `is_flop`, `is_turn`, `is_river` | `True` when the betting round has that name. |
| `call_amount` | The chips that your bot must put in to call. The value `0` means that your bot can check. |
| `my_stack` | The chips that your bot has. |
| `my_bet` | The chips that your bot put in during this betting round. |
| `min_raise_to`, `max_raise_to` | The minimum and the maximum `amount` for `Action.raise_to`. |
| `pot_size` | The chips in the pot. |
| `player_ids`, `stack_sizes`, `current_bets`, `folded`, `all_in` | Data for each seat at the table. `my_index` is the seat of your bot. |
| `action_history` | The previous actions. Each record has `player_id`, `action`, `amount` and `street`. |

### 3.4 Rules for your bot

- **Time limit.** Each turn has a time limit. The organiser sets the limit, usually 15 seconds. If the time limit ends, the server checks for your bot. If a check is not permitted, the server folds for your bot.
- **Time limit without a websocket.** If your bot has no websocket connection, the time limit is 5 seconds. Your terminal then shows `using HTTP polling instead`.
- **Incorrect actions.** The server does not accept an action that is not in `state.legal_actions`. For example, your bot cannot raise when the other player is all-in. Your terminal shows `server: …`. Then the time limit can end before your bot sends a correct action.
- **Errors in `act`.** If `act` causes an exception, the bot process stops. Then the server checks or folds for your bot on each turn. Keep the `try` and `except` block from the example.
- **Blinds.** The blinds become two times larger at regular intervals. A bot that only waits for very good cards loses its chips.

## 4. Test your bot on your computer

1. Make a file `test_my_bot.py`:

   ```python
   from my_bot import MyBot
   from examples.bots.conservative_bot import ExampleConservativeBot
   from player_sdk.testing import play_local_match

   result = play_local_match([MyBot(), ExampleConservativeBot()], max_hands=50)
   print(result.winner_id, result.final_stacks)
   ```

2. Start the test from the root of the repository:

   ```bash
   python test_my_bot.py
   ```

Result: a local server starts. The two bots play a maximum of 50 hands. If no bot loses all its chips in 50 hands, the bot with the most chips wins.

Do the test again until your bot does not stop with an error and sometimes wins.

NOTE: `play_local_match` uses the server in the repository. It does not operate without the repository copy from step 2.

## 5. Get your API key at the event

The organiser shows a **server URL** and a **join code** on the screen.

1. Select a team name. Use only letters, digits, `-` and `_`. The maximum length is 32 characters.
2. Send this command. Replace the three values:

   ```bash
   curl -X POST https://<server-url>/v1/register -H 'Content-Type: application/json' \
     -d '{"player_id": "YOUR-TEAM-NAME", "code": "<join-code>"}'
   ```

3. Make a copy of the `api_key` in the response:

   ```json
   {"player_id": "YOUR-TEAM-NAME", "api_key": "3f9c…"}
   ```

CAUTION: Keep your API key safe. The server cannot show the key again. Do not give your key to other persons. A person with your key can play as your bot.

If the server does not give a key, refer to the table below:

| Response | Cause | Action |
|---|---|---|
| `409` | Another player has this name. | Select a different name. |
| `403 Wrong registration code` | The join code is incorrect. | Examine the code on the screen. |
| `403 Registration is closed` | The tournament started, or the organiser closed the registration. | Ask the organiser for a key. |
| `403 Registration is full` | The player limit is reached. | Ask the organiser for a key. |
| `422` | The team name has a character that is not permitted. | Use only letters, digits, `-` and `_`. |

If you cannot use `curl`, ask the organiser for a key.

To make sure that your key operates, send this command:

```bash
curl https://<server-url>/v1/me -H "Authorization: Bearer <your-key>"
```

Result: `{"player_id": "YOUR-TEAM-NAME"}`.

## 6. Join the tournament

1. Start your bot before the organiser starts the tournament:

   ```bash
   poker-bot my_bot.py --tournament --server-url https://<server-url> --api-key <your-key>
   ```

2. Make sure that your terminal shows these lines:

   ```
   [player_sdk] Playing as YOUR-TEAM-NAME (websocket)
   [player_sdk] Waiting in the tournament lobby
   ```

3. Do not stop the bot. It waits in the lobby until the organiser starts the tournament.

CAUTION: The tournament gives seats only to bots that are in the lobby when it starts. A bot that connects after the start cannot play.

You can also start the bot from Python:

```python
from player_sdk import play_tournament
from my_bot import MyBot

print(play_tournament(MyBot(), api_key="<your-key>", server_url="https://<server-url>"))
```

### 6.1 How the tournament operates

1. **Each round.** The server puts all the remaining bots at tables in a random sequence. A table has a maximum of 9 bots. Each table plays until one bot has all the chips.
2. **Next round.** The winner of each table goes into the next round. The rounds continue until only one table remains.
3. **Final.** The winner of the last table is the champion.

If a table plays the maximum number of hands, the bot with the most chips goes into the next round.

At a showdown, the server shows the name of the winning hand. It does not show the hole cards of the other players.

At the end, your terminal shows `Eliminated in round N` or `Tournament over; champion: …`.

### 6.2 If your bot stops during the tournament

1. Repair your bot.
2. Start it again with the same command and the same key.

Result: the server sends your bot back to its table. If your bot is out of the tournament, the server tells it.

While your bot is disconnected, the server checks or folds for it after 5 seconds on each turn.

## 7. Play a single match

The organiser can also make one match without a tournament. Then the organiser gives you a match ID. Use the `play` function:

```python
from player_sdk import play
from my_bot import MyBot

result = play(
    model=MyBot(),
    api_key="<your-key>",
    server_url="https://<server-url>",
    match_id="<match-id>",
)
print(result.summary)
```

The arguments `model`, `api_key`, `server_url` and `match_id` are necessary. The `play` function does not read environment variables.

| Argument | Necessary | Default | Description |
|---|---|---|---|
| `model` | Yes | — | Your `PokerBot` object. |
| `api_key` | Yes | — | Your API key. |
| `server_url` | Yes | — | The URL of the server. |
| `match_id` | Yes | — | The ID of the match. |
| `player_id` | No | From `GET /v1/me` | Your player name. |
| `timeout_seconds` | No | `10.0` | The time limit for each HTTP request. |
| `transport` | No | `"auto"` | `"auto"`, `"ws"` or `"http"`. Refer to the table below. |
| `poll_interval_seconds` | No | `0.5` | The time between two HTTP requests in HTTP mode. |
| `verbose` | No | `True` | Shows progress and the result in the terminal. |

| Transport | Operation |
|---|---|
| `"auto"` | The bot uses the websocket. If the websocket connection fails, the bot uses HTTP polling. |
| `"ws"` | The bot uses only the websocket. If the connection fails, the bot stops with an error. |
| `"http"` | The bot uses only HTTP polling. Its time limit is 5 seconds on each turn. |

The `poker-bot` command can also play a single match. It reads these environment variables and the `.env` file: `POKER_SERVER_URL`, `POKER_API_KEY`, `POKER_MATCH_ID`, `POKER_PLAYER_ID` and `POKER_TIMEOUT_SECONDS`. Command options have priority over the environment variables.

```bash
poker-bot my_bot.py --server-url https://<server-url> --api-key <your-key> --match-id <match-id>
```

| Option | Description |
|---|---|
| `--server-url` | The URL of the server. |
| `--api-key` | Your API key. |
| `--match-id` | The ID of the match. |
| `--tournament` | Join the tournament lobby. Do not use with `--match-id`. |
| `--transport {auto,ws,http}` | The connection type. The default is `auto`. |
| `--poll-interval` | The time in seconds between two HTTP requests. The default is `0.5`. |

You can also use `python -m player_sdk` in place of `poker-bot`.

## 8. Fault isolation

| Problem | Cause | Action |
|---|---|---|
| `Invalid API key`, `401`, or websocket close code `4401` | The key is incorrect, or the organiser removed your name. | Examine the key. Ask the organiser. The server keeps keys when it starts again. |
| `another copy of this bot connected with the same API key` | You started your bot two times with the same key. The newest copy plays, and the older copy stops. | Do nothing if the newest copy is the one you want. Otherwise stop it and start the bot again. |
| `Could not reach server` | The URL is incorrect, or the server is not available. | Make sure that the URL starts with `https://` and has no `:8000`. Open `https://<server-url>/health` in a browser. The server is available if the page shows `{"ok":true}`. |
| The bot stops with a Python error | Your `act` method has an error. | Repair the error. Start the same `poker-bot` command again. |
| The bot folds, but your code does not operate | Your `act` method is too slow. The time limit ended. | Make `act` faster. |
| `Expected exactly one PokerBot subclass in my_bot.py` | The file has zero or more than one `PokerBot` subclass. | Keep only one `PokerBot` class. Its constructor must have no arguments. |
| `Player belongs to multiple matches` | Your bot is in more than one match. | Use `--match-id` or `POKER_MATCH_ID`. |
| `Websocket unavailable …; using HTTP polling instead` | The server did not accept the websocket. | The bot continues to play. But its time limit is 5 seconds. |

For the HTTP and websocket API, refer to [Architecture](architecture.md#5-http-and-websocket-api).
