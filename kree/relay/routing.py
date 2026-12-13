"""In-memory routing state (CLAUDE.md §6). Nothing is persisted."""

from __future__ import annotations

from collections import OrderedDict

DEFAULT_CAPACITY = 1000


class SeenIds:
    """Bounded set of recently seen ids, used to drop repeated webhook deliveries."""

    def __init__(self, capacity: int = DEFAULT_CAPACITY) -> None:
        self._ids: OrderedDict[str, None] = OrderedDict()
        self._capacity = capacity

    def add(self, msg_id: str) -> bool:
        """Record ``msg_id``. Returns False if it was already seen."""
        if msg_id in self._ids:
            return False
        self._ids[msg_id] = None
        if len(self._ids) > self._capacity:
            self._ids.popitem(last=False)
        return True


class Router:
    """Tracks the Flow B target group and Telegram→WhatsApp ids for quoting."""

    def __init__(self, default_group_id: str, capacity: int = DEFAULT_CAPACITY) -> None:
        self._target = default_group_id
        self._quotes: OrderedDict[int, tuple[str, str]] = OrderedDict()
        self._capacity = capacity

    @property
    def target_group(self) -> str:
        return self._target

    def record(self, tg_msg_id: int, wa_chat_id: str, wa_msg_id: str) -> None:
        """Remember that Telegram message ``tg_msg_id`` was relayed from a WhatsApp message."""
        self._quotes[tg_msg_id] = (wa_chat_id, wa_msg_id)
        if len(self._quotes) > self._capacity:
            self._quotes.popitem(last=False)

    def note_group(self, wa_chat_id: str) -> None:
        """The group most recently talking to the bot becomes the Flow B target."""
        self._target = wa_chat_id

    def quote_for(self, reply_to_tg_id: int | None) -> tuple[str, str] | None:
        """(wa_chat_id, wa_msg_id) to quote for a bot reply, if it replies to a relayed message."""
        if reply_to_tg_id is None:
            return None
        return self._quotes.get(reply_to_tg_id)
