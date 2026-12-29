"""Plain-code check for sentences that say someone is trapped.

It runs beside the LLM, never instead of it. When unsure it leans towards "trapped":
a needless alert costs a staff member one minute, a missed one can cost far more.
"""
import re
from typing import Literal

Verdict = Literal["trapped", "clear"] | None

# "but", "and" and punctuation split a sentence, so "wife is out but two men are inside" works.
_SPLIT = re.compile(r"[.?!,;।\n]+|\b(?:but|lekin|magar|and|aur)\b|(?<!\S)(?:लेकिन|मगर|पर|और)(?!\S)")

_INSIDE = r"(?:andar|andhar|under|inside|in there|in the (?:lift|elevator)|अंदर|अन्दर|भीतर)"
_NOBODY = r"(?:koi (?:bhi )?(?:nahi+n?|nai)|nobody|no ?one|not anyone|कोई (?:भी )?(?:नहीं|नही))"
_PERSON = (
    r"(?:(?:ek|do|teen|char) lock|log|logon|aadmi|admi|aurat|bacch\w*|bachch\w*|bacha|people|persons?|passengers?|someone|somebody|"
    r"child(?:ren)?|kids?|man|men|wom[ae]n|mother|father|wife|husband|sister|brother|daughter|behe?n|be?ti|mer[aei] (?:bhai|beta|didi|dadi|nani)|mummy|papa|maa|uncle|aunty|"
    r"main|mai|mein|hum|we|i am|i'm|we're|लोग|लोगों|आदमी|औरत|बच्च\S*|माँ|मां|पापा|मम्मी|बहन|भाई|बेटी|बेटा|दादी|नानी|अंकल|आंटी|मैं|हम|कोई)"
)

# Cannot get out: contains "nahi", so it must be tested before the negations.
_CANT_LEAVE = re.compile(
    r"(?:bahar|baahar) (?:nahi+n?|nai) (?:nikal|aa|ja)|nikal (?:hi )?(?:nahi+n?|nai) (?:pa|raha|rahe|sak)|"
    r"(?:can't|cannot|can not|unable to) (?:get|come) out|let (?:me|us) out|"
    r"(?:बाहर|बहार) (?:नहीं|नही) (?:निकल|आ|जा)|निकल (?:नहीं|नही) (?:पा|रहे|रहा|सक)"
)
_CLEAR = re.compile(
    r"\bkoi (?:bhi )?an?d(?:h)?ar (?:nahi+n?|nai)|कोई (?:भी )?(?:अंदर|अन्दर) (?:नहीं|नही)|"
    rf"{_NOBODY}.{{0,30}}{_INSIDE}|{_INSIDE}.{{0,20}}{_NOBODY}|{_NOBODY} (?:is |hai |bhi )?(?:trapped|stuck|phas|fas|फंस|फँस)|"
    r"(?:not|isn't|aren't|nahi+n?) (?:trapped|phas|fas)|(?:phas|fas)\w* (?:nahi+n?|nai)|"
    r"\b(?:lift|elevator) (?:is )?(?:khaa?li|empty)|(?:khaa?li|empty) (?:hai|lift)|"
    r"(?:लिफ्ट )?(?:खाली) (?:है|थी|लिफ्ट)|(?:फंसा|फँसा|फंसे|फँसे) (?:हुआ |हुए )?(?:नहीं|नही)|"
    rf"(?:lift|elevator|लिफ्ट) (?:mein|mei|me|main|में) {_NOBODY}(?: hai| है)?$|"
    rf"^{_NOBODY}(?: hai| है| no)?$"
)
_TRAPPED = re.compile(
    r"\btrapped\b|\b(?:ph|f)a+n?s(?:a|e|i|aa|ey|ay)?\b(?: (?:gaya|gaye|gayi|gya|gye|hua|hue|hui|hai|hain|hoon|hu|raha|rahe))|"
    r"फंस|फँस|फ़ंस|फस (?:गए|गये|गया)|"
    rf"\b{_PERSON}\b.{{0,25}}(?:\bstuck\b|{_INSIDE})|{_PERSON}.{{0,25}}(?:अंदर|अन्दर)|"
    rf"\bstuck {_INSIDE}|{_INSIDE}.{{0,12}}\b{_PERSON}\b|(?:अंदर|अन्दर).{{0,12}}{_PERSON}|"
    r"\bandar (?:hi )?(?:hoon|hu|hun|hain|band)\b|(?:अंदर|अन्दर) (?:ही )?(?:हूं|हूँ|हैं|बंद)"
)
# "The lift is stuck" describes a machine, not a person.
_LIFT_STUCK = re.compile(r"\b(?:lift|elevator)\b(?: \w+)? (?:is |has been |got )?(?:(?:ph|f)a+n?s\w* (?:gayi|gai|hui|jati)|stuck)")


def scan(text: str) -> Verdict:
    seen: Verdict = None
    for part in _SPLIT.split(text.lower().replace("’", "'")):
        part = " ".join(part.split())
        if not part:
            continue
        if _CANT_LEAVE.search(part):
            return "trapped"
        if _CLEAR.search(part):
            seen = "clear"
            continue
        if _TRAPPED.search(_LIFT_STUCK.sub(" ", part)):
            return "trapped"
    return seen


_PLAIN_NO = re.compile(r"^(?:(?:ji|arre|are|जी|अरे) )?(?:nahi+n?|nai|no|nope|नहीं|नही)(?: \S+)?$")


def is_plain_no(text: str) -> bool:
    return bool(_PLAIN_NO.match(" ".join(re.sub(r"[.?!,;।]", " ", text.lower()).split())))


_NO_FIRST = re.compile(r"^(?:(?:ji|haan|arre|are|जी|अरे|हाँ|हां) )*(?:nahi+n?|nai|no|nope|नहीं|नही)(?!\S)")
_ALL_WELL = re.compile(
    r"\b(?:sab|sabhi|everyone|everybody|all of (?:us|them)|we all|they all)\b.{0,25}\b(?:bah?ar|baahar|out|safe|fine|okay|ok|theek|thik)\b|"
    r"(?:सब|सभी).{0,25}(?:बाहर|ठीक|सुरक्षित)|\b(?:nobody|no ?one|none)\b(?!(?: is| are)? (?:answer|com|help|pick|listen|hear))|"
    r"(?:कोई|किसी) (?:भी )?(?:को )?(?:\S+ )?(?:नहीं|नही)|\b(?:koi|kisi) (?:bhi )?(?:ko )?(?:\w+ )?(?:nahi+n?|nai)\b"
)
_YES = re.compile(r"^(?:yes|yeah|yep|right|correct|that's right|haan|han|ha|ji|sahi|bilkul|हाँ|हां|जी|सही|बिल्कुल)(?!\S)")


def says_nobody(text: str, question: str = "") -> bool:
    """True when the caller's words can mean "nobody is inside". The AI's word alone is not enough
    to call a lift empty. `question` is what Asha said just before: "yes" answers "nobody inside, right?"."""
    words = " ".join(re.sub(r"[.?!,;।]", " ", text.lower().replace("’", "'")).split())
    if scan(text) == "trapped":
        return False
    return scan(text) == "clear" or bool(_NO_FIRST.search(words) or _ALL_WELL.search(words)) or (
        bool(_YES.search(words)) and scan(question) == "clear")


def denies(text: str) -> bool:
    """True when the caller's own words say nobody is inside, or are just "no"."""
    verdict = scan(text)
    return verdict == "clear" or (verdict is None and is_plain_no(text))
