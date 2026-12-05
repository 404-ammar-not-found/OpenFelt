from typing import Any, Dict, Optional

from .configuration import AdminSDKConfiguration
from .http_transport import AdminHTTPTransport
from .models import EndMatchOptions, MatchCreationOptions


class AdminSDKClient:
    """Synchronous client for the server's admin endpoints.

    Every method accepts ``api_key_being_used`` to send a different admin
    key for that one call, which lets a script act as several admins
    without building a client per key.
    """

    def __init__(self, configuration: AdminSDKConfiguration) -> None:
        self._configuration = configuration
        self._transport = AdminHTTPTransport(configuration)

    def create_match(
        self,
        options: MatchCreationOptions,
        api_key_being_used: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Creates a match; it deals only after ``start_match``."""
        if options.number_of_bots_allowed < 2:
            raise ValueError("number_of_bots_allowed must be at least 2")
        if len(options.player_ids) != options.number_of_bots_allowed:
            raise ValueError(
                "number_of_bots_allowed must match the number of player_ids"
            )

        payload = {
            "player_ids": list(options.player_ids),
            "starting_stack": options.starting_stack,
            "small_blind": options.small_blind,
            "big_blind": options.big_blind,
            "turn_timeout_seconds": options.turn_timeout_seconds,
            "event_log_limit": options.event_log_limit,
            "max_hands": options.max_hands,
            "wait_for_players": options.wait_for_players,
            "blind_increase_every_hands": options.blind_increase_every_hands,
        }
        return self._transport.request_json(
            "POST",
            "/v1/matches",
            payload,
            api_key_override=api_key_being_used,
        )

    def start_match(
        self,
        match_id: str,
        force: bool = False,
        api_key_being_used: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Arms a created match, which deals once every player connects.

        ``force=True`` skips that readiness gate and deals immediately, and
        any absent player is then auto-checked or auto-folded on each turn.
        """
        force_flag = str(force).lower()
        return self._transport.request_json(
            "POST",
            f"/v1/matches/{match_id}/start?force={force_flag}",
            {},
            api_key_override=api_key_being_used,
        )

    def pause_match(
        self,
        match_id: str,
        reason: Optional[str] = None,
        api_key_being_used: Optional[str] = None,
    ) -> Dict[str, Any]:
        return self._transport.request_json(
            "POST",
            f"/v1/matches/{match_id}/pause",
            {"reason": reason},
            api_key_override=api_key_being_used,
        )

    def resume_match(
        self,
        match_id: str,
        reason: Optional[str] = None,
        api_key_being_used: Optional[str] = None,
    ) -> Dict[str, Any]:
        return self._transport.request_json(
            "POST",
            f"/v1/matches/{match_id}/resume",
            {"reason": reason},
            api_key_override=api_key_being_used,
        )

    def end_match(
        self,
        match_id: str,
        options: Optional[EndMatchOptions] = None,
        api_key_being_used: Optional[str] = None,
    ) -> Dict[str, Any]:
        opts = options or EndMatchOptions()
        payload = {"reason": opts.reason, "mode": opts.mode}
        return self._transport.request_json(
            "POST",
            f"/v1/matches/{match_id}/end",
            payload,
            api_key_override=api_key_being_used,
        )

    def get_full_match_state(
        self, match_id: str, api_key_being_used: Optional[str] = None
    ) -> Dict[str, Any]:
        """Unredacted state, including every player's hole cards."""
        return self._transport.request_json(
            "GET",
            f"/v1/matches/{match_id}/full-state",
            None,
            api_key_override=api_key_being_used,
        )

    def get_match_admin_actions(
        self, match_id: str, api_key_being_used: Optional[str] = None
    ) -> Dict[str, Any]:
        return self._transport.request_json(
            "GET",
            f"/v1/matches/{match_id}/admin-actions",
            None,
            api_key_override=api_key_being_used,
        )

    def create_player(
        self,
        player_id: str,
        api_key: Optional[str] = None,
        api_key_being_used: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload = {"player_id": player_id, "api_key": api_key}
        return self._transport.request_json(
            "POST",
            "/v1/admin/players",
            payload,
            api_key_override=api_key_being_used,
        )

    def list_players(
        self, api_key_being_used: Optional[str] = None
    ) -> Dict[str, Any]:
        """Lists all players and their API keys."""
        return self._transport.request_json(
            "GET",
            "/v1/admin/players",
            None,
            api_key_override=api_key_being_used,
        )

    def delete_player(
        self, player_id: str, api_key_being_used: Optional[str] = None
    ) -> Dict[str, Any]:
        """Deletes a player and revokes all API keys."""
        return self._transport.request_json(
            "DELETE",
            f"/v1/admin/players/{player_id}",
            None,
            api_key_override=api_key_being_used,
        )

    def rotate_player_key(
        self,
        player_id: str,
        api_key: Optional[str] = None,
        api_key_being_used: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload = {"api_key": api_key}
        return self._transport.request_json(
            "POST",
            f"/v1/admin/players/{player_id}/rotate-key",
            payload,
            api_key_override=api_key_being_used,
        )

    def get_registration(
        self, api_key_being_used: Optional[str] = None
    ) -> Dict[str, Any]:
        """``{"open", "limit", "registered"}`` for self-registration."""
        return self._transport.request_json(
            "GET",
            "/v1/admin/registration",
            None,
            api_key_override=api_key_being_used,
        )

    def set_registration(
        self,
        open: Optional[bool] = None,
        limit: Optional[int] = None,
        api_key_being_used: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Opens or closes self-registration and sets its limit.

        Fields left as ``None`` are unchanged. Starting a tournament closes
        registration; pass ``open=True`` to reopen it for the next one.
        """
        payload = {
            name: value
            for name, value in (("open", open), ("limit", limit))
            if value is not None
        }
        return self._transport.request_json(
            "POST",
            "/v1/admin/registration",
            payload,
            api_key_override=api_key_being_used,
        )

    def get_lobby(self) -> Dict[str, Any]:
        """Lists bots connected and eligible for the next tournament."""
        return self._transport.request_json("GET", "/v1/lobby", None)

    def start_tournament(
        self,
        api_key_being_used: Optional[str] = None,
        **settings: Any,
    ) -> Dict[str, Any]:
        """Seats every connected bot and starts the tournament.

        ``settings`` are forwarded as the request body: ``starting_stack``,
        ``small_blind``, ``big_blind``, ``turn_timeout_seconds``,
        ``blind_increase_every_hands`` and ``max_hands``. Omitted ones use
        the server defaults, and the last two cannot be set to ``None``.
        """
        return self._transport.request_json(
            "POST",
            "/v1/tournament/start",
            settings,
            api_key_override=api_key_being_used,
        )

    def get_tournament(self) -> Dict[str, Any]:
        return self._transport.request_json("GET", "/v1/tournament", None)
