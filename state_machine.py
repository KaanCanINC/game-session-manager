import logging
from enum import Enum, auto

logger = logging.getLogger(__name__)


class AppState(Enum):
    """
    IDLE: No launcher window detected, no games running.
    STEAM_READY: Launcher is visible on the game workspace, ready for input.
    GAME_RUNNING: At least one game is active; launcher is hidden on
                  a special workspace.
    RESTORING_STEAM: The last game closed; launcher is being moved back
                     to the game workspace.
    """

    IDLE = auto()
    STEAM_READY = auto()
    GAME_RUNNING = auto()
    RESTORING_STEAM = auto()


class StateMachine:
    """
    Single source of truth for session state.

    Transitions are gated by :meth:`transition_to`, which logs every
    change and rejects no-op calls.  The caller (the sync engine) is
    responsible for executing side effects *after* calling transition_to.
    """

    VALID_TRANSITIONS: dict[AppState, set[AppState]] = {
        AppState.IDLE: {AppState.STEAM_READY, AppState.GAME_RUNNING},
        AppState.STEAM_READY: {AppState.GAME_RUNNING, AppState.IDLE, AppState.RESTORING_STEAM},
        AppState.GAME_RUNNING: {AppState.RESTORING_STEAM, AppState.IDLE, AppState.GAME_RUNNING},
        AppState.RESTORING_STEAM: {AppState.STEAM_READY, AppState.GAME_RUNNING, AppState.IDLE},
    }

    def __init__(self) -> None:
        self._state = AppState.IDLE
        self._previous = AppState.IDLE

    @property
    def state(self) -> AppState:
        return self._state

    @property
    def previous(self) -> AppState:
        return self._previous

    def is_(self, state: AppState) -> bool:
        return self._state == state

    def transition_to(self, new_state: AppState) -> bool:
        if new_state == self._state:
            return False

        allowed = self.VALID_TRANSITIONS.get(self._state, set())
        if new_state not in allowed:
            logger.warning(
                "Invalid transition: %s → %s (ignored)",
                self._state.name,
                new_state.name,
            )
            return False

        self._previous = self._state
        self._state = new_state
        logger.info("State: %s → %s", self._previous.name, self._state.name)
        return True

    def force(self, new_state: AppState) -> None:
        """Unconditional set — used during initial sync only."""
        if new_state != self._state:
            self._previous = self._state
            self._state = new_state
            logger.info("State: %s → %s (forced)", self._previous.name, self._state.name)
