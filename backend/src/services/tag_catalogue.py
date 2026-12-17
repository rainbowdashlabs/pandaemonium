from dataclasses import dataclass
from enum import StrEnum


class TagKind(StrEnum):
    """Roles are jobs a deck needs a number of cards for; mechanics are themes a deck is built around."""

    ROLE = "role"
    MECHANIC = "mechanic"


@dataclass(frozen=True)
class TagDefinition:
    """A tag and the Scryfall search whose results carry it."""

    name: str
    kind: TagKind
    query: str


CATALOGUE: tuple[TagDefinition, ...] = (
    TagDefinition("ramp", TagKind.ROLE, "otag:ramp"),
    TagDefinition("draw", TagKind.ROLE, "otag:draw or otag:card-advantage"),
    TagDefinition("removal", TagKind.ROLE, "otag:removal"),
    TagDefinition("board-wipe", TagKind.ROLE, "otag:board-wipe"),
    TagDefinition("counterspell", TagKind.ROLE, "otag:counterspell"),
    TagDefinition("tutor", TagKind.ROLE, "otag:tutor"),
    TagDefinition("protection", TagKind.ROLE, "otag:protection"),
    TagDefinition("recursion", TagKind.ROLE, "otag:recursion"),
    TagDefinition("tokens", TagKind.MECHANIC, "(o:create o:token) or otag:synergy-token"),
    TagDefinition("counters", TagKind.MECHANIC, 'o:"+1/+1 counter"'),
    TagDefinition("graveyard", TagKind.MECHANIC, 'otag:self-mill or otag:reanimate or o:"from your graveyard"'),
    TagDefinition("sacrifice", TagKind.MECHANIC, "otag:sacrifice-outlet or otag:death-trigger or otag:synergy-sacrifice"),
    TagDefinition("spells", TagKind.MECHANIC, 'otag:cast-trigger or o:"instant or sorcery spell"'),
    TagDefinition("lifegain", TagKind.MECHANIC, "otag:lifegain or otag:synergy-lifegain"),
    TagDefinition("artifacts", TagKind.MECHANIC, "otag:synergy-artifact"),
    TagDefinition("enchantments", TagKind.MECHANIC, "otag:synergy-enchantment"),
    TagDefinition("equipment", TagKind.MECHANIC, "otag:synergy-equipment or t:equipment"),
    TagDefinition("auras", TagKind.MECHANIC, "otag:synergy-aura or t:aura"),
    TagDefinition("flicker", TagKind.MECHANIC, "otag:flicker or otag:blink"),
    TagDefinition("landfall", TagKind.MECHANIC, "otag:landfall or o:landfall"),
    TagDefinition("mill", TagKind.MECHANIC, "otag:mill"),
    TagDefinition("discard", TagKind.MECHANIC, "otag:discard"),
    TagDefinition("burn", TagKind.MECHANIC, "otag:burn"),
    TagDefinition("typal", TagKind.MECHANIC, "otag:typal"),
    TagDefinition("extra-combat", TagKind.MECHANIC, 'o:"additional combat"'),
)

BY_NAME = {definition.name: definition for definition in CATALOGUE}
