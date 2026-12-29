import pytest

from app.match import match_building, match_lift
from app.safety import denies, scan

BUILDINGS = [
    {"id": 1, "name": "Sunrise Heights", "aliases": ["सनराइज हाइट्स"]},
    {"id": 2, "name": "Sunrise Residency", "aliases": ["सनराइज रेजीडेंसी"]},
    {"id": 3, "name": "Lotus Tower", "aliases": ["लोटस टावर"]},
    {"id": 4, "name": "Green Park Apartments", "aliases": ["Green Park"]},
]


@pytest.mark.parametrize("text", [
    "do log andar hain",
    "दो लोग अंदर हैं",
    "Lift band hai, do log andar hain.",
    "nahi do log andar hain",
    "No, two people are inside",
    "main lift ke andar hoon",
    "मैं लिफ्ट में फंस गया हूं",
    "hum phas gaye hain",
    "I am stuck in the lift",
    "we're stuck",
    "someone is trapped",
    "meri mummy andar hain",
    "bahar nahi nikal pa rahe",
    "बाहर नहीं निकल पा रहे",
    "we can't get out",
    "koi andar phasa hua hai",
    "ek bachcha andar hai",
    "wife is out but two men are inside",
    "lift stuck hai aur andar log hain",
    "कोई अंदर है",
    "I think there is a person in there",
    "andar meri behen hai",
    "uhh do lock under hai",  # how speech-to-text may hear "do log andar hain"
])
def test_trapped(text):
    assert scan(text) == "trapped"


@pytest.mark.parametrize("text", [
    "andar koi nahi hai",
    "koi andar nahi hai",
    "अंदर कोई नहीं है",
    "कोई अंदर नहीं है",
    "nobody is inside",
    "no one is trapped",
    "koi nahi phasa hai",
    "lift khali hai",
    "nahi, koi nahi",
])
def test_clear(text):
    assert scan(text) == "clear"


@pytest.mark.parametrize("text", [
    "lift phas gayi hai third floor par",
    "the lift is stuck",
    "darwaza band nahi ho raha",
    "Sunrise Heights, lift B",
    "andar ki light kharab hai",
    "haan",
    "awaaz aa rahi hai",
])
def test_says_nothing_about_people(text):
    assert scan(text) is None


def test_building_match():
    assert match_building("sunrise heights", BUILDINGS).found["id"] == 1
    assert match_building("sunrize hights", BUILDINGS).found["id"] == 1
    assert match_building("लोटस टावर", BUILDINGS).found["id"] == 3
    assert match_building("green park", BUILDINGS).found["id"] == 4
    close = match_building("sunrise", BUILDINGS)
    assert close.found is None and {b["id"] for b in close.options} == {1, 2}
    assert match_building("taj mahal hotel", BUILDINGS).found is None


def test_lift_match():
    letters = [{"id": 1, "label": "A"}, {"id": 2, "label": "B"}]
    assert match_lift("lift B", letters)["id"] == 2
    assert match_lift("doosri wali lift", letters)["id"] == 2
    assert match_lift("lift number 1", letters)["id"] == 1
    assert match_lift(None, letters) is None
    assert match_lift("lift 7", letters) is None
    assert match_lift(None, letters[:1])["id"] == 1


@pytest.mark.parametrize("text, no", [
    ("nahi", True), ("No.", True), ("नहीं जी", True), ("nahi, lift mein koi nahi hai", True), ("nobody is inside", True),
    ("Lotus Tower", False), ("Nahi sorry, Sunrise Residency, lift A", False), ("nahi do log andar hain", False), ("haan", False),
])
def test_denies(text, no):
    assert denies(text) is no


def test_a_common_word_alone_never_picks_a_building():
    for word in ("park", "tower", "heights"):
        match = match_building(word, BUILDINGS)
        assert match.found is None and match.options
