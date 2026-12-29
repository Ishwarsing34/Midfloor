"""Match a spoken building and lift to the sample data."""
import re
from dataclasses import dataclass

from rapidfuzz import fuzz

_NUMBERS = {
    "one": "1", "first": "1", "ek": "1", "pehli": "1", "एक": "1", "पहली": "1",
    "two": "2", "second": "2", "do": "2", "doosri": "2", "dusri": "2", "दो": "2", "दूसरी": "2",
    "ए": "A", "बी": "B", "bee": "B", "सर्विस": "SERVICE", "goods": "SERVICE",
}
_FILLER = re.compile(r"\b(?:lift|elevator|number|no|nambar|wali|the)\b|लिफ्ट|नंबर|वाली|[#.\-]")

# Said alone, these fit almost any building, so they must not choose one.
_COMMON = set("park tower towers heights residency apartment apartments business centre center building society complex".split())


@dataclass
class BuildingMatch:
    found: dict | None
    options: list[dict]
    likely: dict | None = None  # sounds like this one, but ask the caller before saving it


def _unlike(spoken: str, name: str) -> list[str]:
    """The spoken words that fit no word of the name."""
    words = re.findall(r"\S+", name.lower())
    return [w for w in spoken.split() if max(fuzz.ratio(w, n) for n in words) < 75]


def _how_sure(spoken: str, building: dict) -> str:
    """Sharing only a word such as "tower" proves nothing: "Blue Tower" is not Lotus Tower."""
    best = "no"
    for name in [building["name"], *building["aliases"]]:
        if fuzz.ratio(spoken.replace(" ", ""), name.lower().replace(" ", "")) >= 88 or not _unlike(spoken, name):
            return "sure"
        own = [w for w in name.lower().split() if w not in _COMMON]
        if any(fuzz.ratio(w, n) >= 60 for w in spoken.split() if w not in _COMMON for n in own):
            best = "likely"
    return best


def was_mentioned(building: dict, sentences: list[str]) -> bool:
    """Whether anyone on the call said something like this name. An AI model sometimes makes one up."""
    own = {w for name in [building["name"], *building["aliases"]] for w in name.lower().split() if w not in _COMMON}
    said = {w for s in sentences for w in re.findall(r"[^\s.,;:?!।\-]{3,}", s.lower())}
    joined = [a + b for s in sentences for a, b in zip(s.lower().split(), s.lower().split()[1:])]  # "sun rise"
    return any(fuzz.ratio(w, n) >= 70 for w in [*said, *joined] for n in own)


def match_building(spoken: str, buildings: list[dict]) -> BuildingMatch:
    words = re.sub(r"[.,\-]", " ", spoken.lower()).split()
    spoken = " ".join([w for w in words if w not in ("building", "society", "complex")] or words)
    if not spoken:
        return BuildingMatch(None, [])

    def score(building: dict) -> float:
        names = [building["name"], *building["aliases"]]
        return max(
            (fuzz.token_set_ratio(spoken, n.lower()) + fuzz.ratio(spoken, n.lower())) / 2 for n in names
        )

    ranked = sorted(((score(b), b) for b in buildings), key=lambda x: -x[0])
    good = [(s, b) for s, b in ranked if s >= 62]
    if not good:
        return BuildingMatch(None, [])
    if set(spoken.split()) <= _COMMON:
        return BuildingMatch(None, [b for _, b in good])
    close = [b for s, b in good if good[0][0] - s < 12]
    # "Sunrise" alone fits two buildings equally well, so ask instead of guessing.
    if len(close) > 1:
        return BuildingMatch(None, close)
    sure = _how_sure(spoken, close[0])
    if sure == "no":
        return BuildingMatch(None, [])
    return BuildingMatch(close[0], []) if sure == "sure" else BuildingMatch(None, [], close[0])


def match_lift(spoken: str | None, lifts: list[dict]) -> dict | None:
    if len(lifts) == 1:
        return lifts[0]
    if not spoken:
        return None
    word = " ".join(_FILLER.sub(" ", spoken.lower()).split())
    label = _NUMBERS.get(word, word).upper()
    exact = [x for x in lifts if x["label"].upper() == label]
    if exact:
        return exact[0]
    # Callers say "lift 1" in a building that uses letters, and the other way round.
    swap = {"1": "A", "2": "B", "A": "1", "B": "2"}.get(label)
    return next((x for x in lifts if x["label"].upper() == swap), None)
