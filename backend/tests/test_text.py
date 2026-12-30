import pytest

from app.match import clearly_named, match_building, match_lift
from app.safety import denies, says_nobody, scan

BUILDINGS = [
    {"id": 1, "name": "Sunrise Heights", "aliases": ["सनराइज हाइट्स"]},
    {"id": 2, "name": "Sunrise Residency", "aliases": ["सनराइज रेजीडेंसी"]},
    {"id": 3, "name": "Lotus Tower", "aliases": ["लोटस टावर"]},
    {"id": 4, "name": "Green Park Apartments", "aliases": ["Green Park", "ग्रीन पार्क"]},
    {"id": 6, "name": "Orchid Business Centre", "aliases": ["Orchid Center"]},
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


@pytest.mark.parametrize("word", ["blue tower", "silver heights", "raj residency", "kamla tower", "awkward business centre"])
def test_a_shared_word_does_not_make_it_our_building(word):
    match = match_building(word, BUILDINGS)
    assert match.found is None and match.likely is None


@pytest.mark.parametrize("word", ["lotus star", "lotus tawar"])
def test_a_misheard_name_is_likely_but_not_sure(word):
    match = match_building(word, BUILDINGS)
    assert match.found is None and match.likely["id"] == 3


@pytest.mark.parametrize("word,building", [("lotus", 3), ("lotus tower building", 3), ("greenpark", 4), ("green part apartment", 4), ("sun rise height", 1)])
def test_small_differences_are_still_sure(word, building):
    assert match_building(word, BUILDINGS).found["id"] == building


SURE = "Just to be sure, nobody is inside the lift now and nobody is hurt, is that right?"


@pytest.mark.parametrize("text,question,nobody", [
    ("sab theek hai", "", True), ("everyone is out now", "", True), ("nahi yaar, bas darwaza kharab hai", "", True),
    ("किसी को चोट नहीं लगी", "", True), ("Yes", SURE, True), ("हाँ, सही है", SURE, True),
    ("haan", "", False), ("hmm haan woh traffic matlab", "", False), ("hello, koi hai? awaaz nahi aa rahi", "", False),
    ("nobody is answering", "", False), ("No, my mother is inside", "", False), ("Yes, two people are inside", SURE, False),
])
def test_what_counts_as_nobody_inside(text, question, nobody):
    assert says_nobody(text, question) is nobody


@pytest.mark.parametrize("said, building, clear", [
    ("Lotus star lift number one.", 3, False),
    ("Lotus Tower, lift number one", 3, True),
    ("हां, Lotus Tower.", 3, True),
    ("हम लोटस टावर में हैं", 3, True),
    ("हम लोटस टॉवर में हैं", 3, True),
    ("Lotus, lift one", 3, True),
    ("main Lotus mein hoon", 3, True),
    ("Sunrise Residency, lift A", 1, False),
    ("Sunrise, lift A", 1, False),
    ("sun rise heights lift B", 1, True),
    ("ग्रीन पार्क, lift 2", 4, True),
    ("Orchid mein, service lift", 6, True),
    ("Orchid business center", 6, True),
])
def test_whether_the_words_fit_the_building(said, building, clear):
    chosen = next(b for b in BUILDINGS if b["id"] == building)
    assert clearly_named(chosen, BUILDINGS, [said]) is clear


def test_a_name_split_over_two_turns_still_fits():
    assert clearly_named(BUILDINGS[1], BUILDINGS, ["Sunrise", "Residency, Bandra wali, lift A"])
    assert not clearly_named(BUILDINGS[0], BUILDINGS, ["Sunrise", "Residency, Bandra wali, lift A"])
