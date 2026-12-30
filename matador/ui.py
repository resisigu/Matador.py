"""Builders for Matador's native message and interaction components."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Mapping, Sequence

from .utils import snowflake


def serialize(value: Any) -> Any:
    if hasattr(value, "to_dict"):
        return value.to_dict()
    if isinstance(value, Mapping):
        return {k: serialize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [serialize(v) for v in value]
    return value


def present(values: dict[str, Any]) -> dict[str, Any]:
    return {k: serialize(v) for k, v in values.items() if v is not None}


@dataclass
class Card:
    title: str | None = None
    text: str | None = None
    color: str | None = None
    fields: list[dict[str, str]] = field(default_factory=list)

    def add_field(self, *, name: str, value: str) -> Card:
        self.fields.append({"name": name, "value": value})
        return self

    def to_dict(self) -> dict[str, Any]:
        return present({"title": self.title, "text": self.text, "color": self.color,
                        "fields": self.fields or None})


class Embed(Card):
    """Discord-style spelling for Matador cards (only supported card fields)."""
    def __init__(self, *, title: str | None = None, description: str | None = None,
                 color: str | int | None = None, colour: str | int | None = None) -> None:
        if color is not None and colour is not None:
            raise ValueError("Use color or colour, not both")
        shade = color if color is not None else colour
        if type(shade) is int:
            if not 0 <= shade <= 0xffffff:
                raise ValueError("Expected a 24-bit RGB color")
            shade = f"#{shade:06x}"
        super().__init__(title, description, shade)

    @property
    def description(self) -> str | None:
        return self.text

    @description.setter
    def description(self, value: str | None) -> None:
        self.text = value

    def add_field(self, *, name: str, value: str, inline: bool = False) -> Embed:
        # Matador cards do not have an inline layout bit.
        super().add_field(name=name, value=value)
        return self


@dataclass
class Button:
    label: str
    id: str | None = None
    url: str | None = None
    main: bool | None = None
    color: str | None = None

    def __post_init__(self) -> None:
        if bool(self.id) == bool(self.url):
            raise ValueError("A button needs exactly one of id or url")
        if self.color not in (None, "red", "green", "blue"):
            raise ValueError("Unsupported button color")

    def to_dict(self) -> dict[str, Any]:
        return present(asdict(self))


@dataclass
class Choice:
    value: str
    label: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass
class Menu:
    id: str
    hint: str | None = None
    choices: list[Choice | Mapping[str, Any]] = field(default_factory=list)

    def add_choice(self, *, value: str, label: str) -> Menu:
        self.choices.append(Choice(value, label))
        return self

    def to_dict(self) -> dict[str, Any]:
        return present({"id": self.id, "hint": self.hint, "choices": self.choices})


@dataclass
class FormField:
    id: str
    label: str
    long: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        return present(asdict(self))


@dataclass
class Form:
    id: str
    title: str
    fields: list[FormField | Mapping[str, Any]] = field(default_factory=list)

    def add_field(self, *, id: str, label: str, long: bool | None = None) -> Form:
        self.fields.append(FormField(id, label, long))
        return self

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "fields": serialize(self.fields)}


def message_payload(content: str | None = None, *,
                    cards: Sequence[Card | Mapping[str, Any]] | None = None,
                    buttons: Sequence[Button | Mapping[str, Any]] | None = None,
                    menus: Sequence[Menu | Mapping[str, Any]] | None = None,
                    files: Sequence[Any] | None = None, reply_to: Any = None,
                    previews: bool | None = None, card: Card | None = None,
                    embed: Card | None = None, embeds: Sequence[Card] | None = None) -> dict[str, Any]:
    if embed is not None or embeds is not None:
        if card is not None or cards is not None or (embed is not None and embeds is not None):
            raise ValueError("Use only one of card/cards/embed/embeds")
        card, cards = embed, embeds
    if card is not None:
        if cards is not None:
            raise ValueError("Use card or cards, not both")
        cards = [card]
    for values, limit, name in ((cards, 10, "cards"), (buttons, 25, "buttons"), (menus, 5, "menus")):
        if values is not None and len(values) > limit:
            raise ValueError(f"Maximum {limit} {name}")
    return present({"content": content, "cards": cards, "buttons": buttons, "menus": menus,
                    "files": [snowflake(x) for x in files] if files is not None else None,
                    "reply_to": snowflake(reply_to) if reply_to is not None else None,
                    "previews": previews})
