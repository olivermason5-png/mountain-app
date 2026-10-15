"""Reads what a hiker actually found on the trail from a trail report, as short tags and a summary.

Hikers write long, chatty reports, and much of what they mention isn't what they found: "spikes
would be essential if there's any ice" is advice, and "no ice yet" says the opposite of ice. So each
sentence is checked for the conditions below, and a mention only counts when the sentence reports it
rather than supposing, advising or denying it. The report's Surface Conditions boxes, which hikers
tick themselves, always count.

The result is ours, not the hiker's words: a few tags, a summary under 100 characters, and the best
and worst ground found, for the rating engine. Nothing of the report's own text is passed on.
"""
import re
from dataclasses import dataclass

SUMMARY_MAX = 100
GROUND_ORDER = ("DRY", "WET", "SNOW", "ICE")


@dataclass(frozen=True)
class Condition:
    key: str
    label: str            # the tag on the card
    phrase: str           # how the summary says it
    ground: str | None    # what it means for footing, if anything
    pattern: re.Pattern
    deniable: bool = True  # "no ice", "ice-free" and the like cancel it


def _c(key, label, phrase, ground, pattern, deniable=True):
    return Condition(key, label, phrase, ground, re.compile(pattern, re.I), deniable)


# In order of how much they matter to a hiker; tags and the summary follow this order.
CONDITIONS = (
    _c("ice", "Ice", "ice on the trail", "ICE", r"\bice\b(?![- ]?(free|axe))|\bicy\b|verglas|\bglaze[d]?\b"),
    _c("rime", "Rime ice", "rime ice up high", "ICE", r"\brime\b"),
    _c("posthole", "Deep snow", "deep, soft snow", "SNOW", r"posthol"),
    _c("snow", "Snow", "snow on the trail", "SNOW", r"\bsnow(y|ed|pack)?\b|\bdusting\b|\bmonorail\b|\bslush"),
    _c("traction", "Traction used", "traction needed", "SNOW",
       r"\b(wore|used|needed|put on|threw on|strapped on)\b[^.;]{0,20}\b(micro ?spikes|spikes|crampons|traction)\b",
       deniable=False),
    _c("mud", "Mud", "mud", "WET", r"\bmud(dy)?\b"),
    _c("slippery", "Slippery rock", "slippery rock", "WET",
       r"\b(slick|slippery)\b|\bwet\b[^.;,]{0,15}\b(rock|rocks|slabs?|ledges?|roots)\b"),
    _c("high_water", "High water", "high water at crossings", "WET",
       r"\b(high|swollen|raging|deep)\b[^.;]{0,25}\b(water|crossings?|brook|river|stream)\b|\bford(ed|ing)?\b"),
    _c("wet", "Wet trail", "wet trail", "WET", r"\bwet\b|\bstanding water\b|\bflood(ed|ing)?\b"),
    _c("blowdowns", "Blowdowns", "blowdowns", None, r"blow-?downs?|\b(trees?|branches) (down|across)\b|\bfallen trees?\b"),
    _c("hard_to_follow", "Hard to follow", "trail hard to follow in spots", None,
       r"\blost the (trail|path)\b|\bhard to follow\b|\bpoorly (marked|blazed)\b|\bbushwhack", deniable=False),
    _c("easy_crossings", "Easy crossings", "easy stream crossings", None,
       r"\b(trivial|easy|low|simple|minor)\b[^.;]{0,25}\b(crossings?|brook|stream)\b|\brock ?hop", deniable=False),
    _c("busy", "Busy", "crowds", None,
       r"\bjam[- ]packed\b|\bcrowd(ed|s)?\b|\blot (was )?full\b|\bfull lot\b|\bovercrowded\b|\bbusy\b"),
    _c("bugs", "Bugs", "bugs out", None, r"\bbugs?\b|black ?flies|mosquito|\bgnats\b"),
    _c("wind", "Windy", "windy up top", None, r"\bwind(y|s)?\b|\bgust"),
    _c("dry", "Dry trail", "dry trail", "DRY", r"\bdry\b|\bbare\b"),
)
BY_KEY = {c.key: c for c in CONDITIONS}

# A sentence that supposes or advises instead of reporting: "if", "would", "might", "in case".
HYPOTHETICAL = re.compile(
    r"\b(if|would|could|might|should|in case|unless|expect|expecting|forecast|will|once it|as it (snows|gets)"
    r"|whenever|next time|later in the (season|year))\b|'ll\b", re.I)
# Words that deny what follows within a few words: "no ice", "not icy", "free of snow".
DENIAL = re.compile(r"\b(no|not|zero|without|free of|none of|never|nothing)\b(\W+\w+){0,2}\W*$", re.I)
DENIED_AFTER = re.compile(r"^[- ]?(free|gone|melted)\b", re.I)
# Recommending gear: advice, not a report of conditions. Only counts with a word that recommends it,
# so "we packed spikes but didn't need them" isn't advice.
GEAR = re.compile(r"\b(micro ?spikes|spikes|crampons|traction|snowshoes)\b", re.I)
RECOMMEND = re.compile(r"\b(essential|recommend\w*|bring|carry|necessary|must|should|advis\w*|a good idea)\b", re.I)


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def _denied(sentence: str, match: re.Match) -> bool:
    before = sentence[:match.start()].split(",")[-1]
    return bool(DENIAL.search(before) or DENIED_AFTER.search(sentence[match.end():]))


def found_in(text: str, reported_only: bool = True) -> tuple[list[str], bool]:
    """The condition keys a text reports, and whether it advises bringing traction.

    With reported_only, sentences that suppose or advise ("traction would help if it's icy") add
    nothing but the traction advice. Ticked boxes are passed with reported_only=False.
    """
    keys, advise_traction = [], False
    for sentence in sentences(text):
        if reported_only and HYPOTHETICAL.search(sentence):
            advise_traction |= bool(GEAR.search(sentence) and RECOMMEND.search(sentence))
            continue
        for condition in CONDITIONS:
            match = condition.pattern.search(sentence)
            if match and not (condition.deniable and _denied(sentence, match)) and condition.key not in keys:
                keys.append(condition.key)
    return keys, advise_traction


def summary(keys: list[str], advise_traction: bool) -> str:
    """A short plain summary of the tags, under SUMMARY_MAX characters."""
    phrases = [BY_KEY[k].phrase for k in keys if k != "dry"]
    dry = "dry" in keys
    footing = [k for k in keys if BY_KEY[k].ground in ("WET", "SNOW", "ICE")]
    advice = " Bring traction." if advise_traction and not any(BY_KEY[k].ground in ("SNOW", "ICE") for k in keys) else ""

    def build(parts):
        if dry and footing:
            text = "Dry in places, with " + _join(parts)
        elif dry:
            text = "Dry trail" + (", " + _join(parts) if parts else "")
        else:
            text = _join(parts)
            text = text[:1].upper() + text[1:]
        return (text + "." if text else "") + advice

    while phrases and len(build(phrases)) > SUMMARY_MAX:
        phrases.pop()
    text = build(phrases)
    return text if text.strip(". ") else ("No conditions noted." + advice).strip()


def _join(parts: list[str]) -> str:
    if len(parts) < 2:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def read(fields: dict) -> dict:
    """Tags, a summary and the ground range for one report's fields (see netc.FIELDS)."""
    ticked, _ = found_in(fields.get("surface", "").replace(",", "."), reported_only=False)
    written = []
    advise = False
    for name in ("comments", "water", "maintenance", "parking"):
        keys, advice = found_in(fields.get(name, ""))
        written += keys
        advise |= advice
    advise |= bool(GEAR.search(fields.get("equipment", "")))
    keys = [c.key for c in CONDITIONS if c.key in ticked or c.key in written]
    # A wet-trail tag says nothing new beside slippery rock or mud.
    if "wet" in keys and ({"slippery", "mud"} & set(keys)):
        keys.remove("wet")
    grounds = sorted({BY_KEY[k].ground for k in keys if BY_KEY[k].ground}, key=GROUND_ORDER.index)
    return {
        "tags": [{"label": BY_KEY[k].label, "ground": BY_KEY[k].ground} for k in keys]
                + ([{"label": "Bring traction", "ground": None}] if advise and "traction" not in keys else []),
        "summary": summary(keys, advise),
        "ground_best": grounds[0] if grounds else None,
        "ground_worst": grounds[-1] if grounds else None,
    }
