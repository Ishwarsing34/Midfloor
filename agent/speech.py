"""Small checks on words: which language the caller speaks, whether they say it is solved,
and Asha's own grammar. Plain code, because the models get these wrong now and then."""
import re

_END = r"(?=[\s.,?!।]|$)"  # \b does not work after Hindi vowel signs

_HINDI = set("""है हैं हूँ हूं हो था थी थे में मैं हम आप का की के को से ने पर और या नहीं नही हाँ हां जी क्या कोई कौन एक दो तीन
लोग आदमी अंदर अन्दर बाहर लिफ्ट बंद गई गया गए गयी रहा रही रहे यह ये वो वह मेरा मेरी मेरे अभी नाम ठीक मदद
hai hain hoon hu tha thi mein mai hum aap ka ki ke ko se ne aur nahi nahin nai haan han ji kya koi kaun ek teen
log aadmi andar bahar band gayi gaya gaye raha rahi rahe yeh ye woh mera meri mere abhi naam theek thik madad lekin""".split())
_ENGLISH = set("""the a an is are am was were i i'm we we're you he she it it's they my our your his her there here this that in on at
of to for with and but not no yes yeah don't doesn't isn't can can't cannot what which where who how have has had been
be do does did will would please help name someone somebody nobody everyone people inside outside stuck trapped working
stopped know live need thank thanks one's nothing something now just all""".split())


def language(text: str, before: str | None = None) -> str | None:
    """"hi" or "en". Names and single words such as "Park" keep the language used before."""
    words = re.findall(r"[a-z']+|[\u0900-\u097f]+", text.lower().replace("’", "'"))
    hindi, english = sum(w in _HINDI for w in words), sum(w in _ENGLISH for w in words)
    if hindi != english:
        return "hi" if hindi > english else "en"
    in_hindi_letters = sum("\u0900" <= w[0] <= "\u097f" for w in words)
    return "hi" if in_hindi_letters * 2 > len(words) else before


# The speech service sometimes drops the last sound: "my problem is resolve now".
_SOLVED = re.compile(
    r"\b(?:is|are|was|been|got|already|it's|that's|problem|issue) (?:now |all |already |been )?(?:resolve|solve|fix|sort)(?:d|ed)?\b|"
    r"\b(?:resolved|solved|sorted out|been fixed|is fixed|got fixed|it's fixed|working (?:now|again|fine))\b|"
    r"(?:ठीक|सही|हल|सॉल्व|सॉल्व्ड|रिजॉल्व|रिसॉल्व|solve|resolve|fix|theek|thik|sahi|hal) (?:हो|ho) (?:गई|गयी|गया|गए|चुकी|चुका|gay\w*|gai|gya|chuk\w*)"
)
# "It is not solved", "when will it be solved", "get it solved": the problem is still there.
_NOT_YET = re.compile(
    r"\?|\b(?:not|never|no|nahi+n?|nai|when|will|would|can|could|should|want|need|get|how|until|unless|if|kab|agar)\b|n't\b|"
    r"(?:नहीं|नही|कब|अगर|चाहिए|चाहता|चाहती|होगा|होगी|कैसे)"
)


def solved(text: str) -> bool:
    """True when the caller plainly says that the problem is over."""
    text = " ".join(text.lower().replace("’", "'").split())
    return bool(_SOLVED.search(text)) and not _NOT_YET.search(text)


_FEMININE = [
    (re.compile(rf"(रह|चुक|सक|आय|बैठ)ा(\s+(?:हूँ|हूं)){_END}"), lambda m: {"आय": "आई"}.get(m[1], m[1] + "ी") + m[2]),
    (re.compile(rf"गया(\s+(?:हूँ|हूं)){_END}"), r"गई\1"),
    (re.compile(rf"ता(\s+(?:हूँ|हूं)){_END}"), r"ती\1"),
    (re.compile(rf"((?:ू|ऊ|ु|उ)[ँं])गा{_END}"), r"\1गी"),
    (re.compile(rf"समझ(\s+)गया{_END}"), r"समझ\1गई"),
]


def feminine(text: str) -> str:
    """Hindi verbs show the speaker's gender. Corrects "रहा हूँ" to "रही हूँ", and the like."""
    for pattern, new in _FEMININE:
        text = pattern.sub(new, text)
    return text


class Feminine:
    """The same correction on a reply that arrives in pieces. It holds back the last two words."""

    def __init__(self) -> None:
        self.held = ""

    def add(self, piece: str) -> str:
        self.held = feminine(self.held + piece)
        spaces = [m.start() for m in re.finditer(r"\s", self.held)]
        cut = spaces[-2] if len(spaces) > 1 else 0
        ready, self.held = self.held[:cut], self.held[cut:]
        return ready

    def rest(self) -> str:
        ready, self.held = feminine(self.held), ""
        return ready


# Claims that help is physically coming, or when. Only a person can promise that.
_WHO = r"(?:help|assistance|rescue|someone|somebody|team|staff|technicians?|engineers?|they|he|she)"
_COMING = re.compile(
    rf"\b{_WHO}\b.*\b(?:on (?:the|its|their|his|her) way|coming|en route|arriv\w+|reach(?:es|ing)? you|dispatched|"
    rf"will (?:soon |shortly |quickly )?(?:be there|be with you|reach|come|get to you)|(?:is|are|was|were|been|being) sent)\b|"
    rf"\b(?:sending|sent|dispatched|dispatching)\b.*\b(?:help|assistance|team|staff|someone|technicians?|engineers?|(?-i:[A-Z][a-z]+ [A-Z][a-z]+))\b|"
    r"(?:मदद|सहायता|हेल्प|टीम|स्टाफ|टेक्\w*|तकनीशियन|help|team|staff|technician|वे|कोई).*(?:पहुँच|पहुंच|रास्ते|भेज|निकल (?:चुक|गए|गई)|आ रह|आ जाए|आएग|आयेग)",
    re.IGNORECASE,
)
_WHEN = re.compile(r"\b(?:in|within)\b.*\bminutes?\b|(?:मिनट|minutes?) (?:में|के अंदर)", re.IGNORECASE)
_NOT_A_PROMISE = re.compile(r"\b(?:cannot|can't|not|don't|unable)\b|नहीं|नही|(?:^|\s)(?:अगर|if)\s", re.IGNORECASE)
_TECHNICIAN = re.compile(r"technician|engineer|टेक्|तकनीशियन|(?-i:[A-Z][a-z]+ [A-Z][a-z]+)", re.IGNORECASE)


def promises_help(text: str, technician_asked: bool = False) -> bool:
    """True when the words say that help is coming, or how soon. A technician may be named once one has been asked."""
    text = re.sub(r"(?i)\b(?:don't|do not) worry\b|चिंता (?:न|नहीं|मत)\b", "", text.replace("’", "'"))
    if _NOT_A_PROMISE.search(text):
        return False
    if _WHEN.search(text):
        return True
    return bool(_COMING.search(text)) and not (technician_asked and _TECHNICIAN.search(text))


class Honest:
    """Checks a reply clause by clause as it arrives and swaps a false promise for what is known to be true."""

    def __init__(self, truth, technician_asked: bool = False) -> None:
        self.truth, self.technician_asked = truth, technician_asked
        self.held, self.told, self.removed = "", False, 0

    def _check(self, clause: str) -> str:
        if not promises_help(clause, self.technician_asked):
            return clause
        self.removed += 1
        if self.told:
            return ""
        self.told = True
        return f" {truth} " if (truth := self.truth()) else ""

    def add(self, piece: str) -> str:
        *ready, self.held = re.split(r"(?<=[,.?!।;])(?=\s)", self.held + piece)
        return "".join(map(self._check, ready))

    def rest(self) -> str:
        ready, self.held = self._check(self.held), ""
        return ready
