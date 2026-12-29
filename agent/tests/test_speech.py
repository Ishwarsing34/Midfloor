import pytest

import prompts
import speech
from speech import Feminine, feminine, language, solved


@pytest.mark.parametrize("text, before, expected", [
    ("एक आदमी", None, "hi"),
    ("It में दो लोग हैं, एक आदमी घायल है.", "en", "hi"),
    ("Lift number five building का नाम है.", None, "hi"),
    ("do log andar hain", None, "hi"),
    ("We live in O Living.", "hi", "en"),
    ("We live in the लोटस टावर", "hi", "en"),
    ("I don't know the building name. I'm in the first building.", "hi", "en"),
    ("My problem is resolved", "hi", "en"),
    ("Lotus Tower, lift number one", "hi", "hi"),
    ("Park", "en", "en"),
    ("XYZ", None, None),
])
def test_language(text, before, expected):
    assert language(text, before) == expected


@pytest.mark.parametrize("text", [
    "My problem is resolved", "My problem is resolve now.", "issue solved", "Okay, the issue has been solved now, thanks", "it's fixed", "The lift is working again",
    "ठीक हो गया", "मेरी problem solve हो गई है", "मेरी समस्या हल हो गई", "lift theek ho gayi",
])
def test_solved(text):
    assert solved(text)


@pytest.mark.parametrize("text", [
    "My problem is not resolved", "It isn't fixed", "when will it be resolved", "I want it resolved", "How do I fix this problem", "The problem is the door", "Please get it fixed",
    "अभी ठीक नहीं हुई", "कब ठीक हो गई थी?", "दोनों ठीक हैं, किसी को चोट नहीं लगी", "the lift is stuck", "is it resolved?",
])
def test_not_solved(text):
    assert not solved(text)


@pytest.mark.parametrize("wrong, right", [
    ("मैं सही बिल्डिंग नहीं पहचान पा रहा हूँ.", "मैं सही बिल्डिंग नहीं पहचान पा रही हूँ."),
    ("मैं समझ गया, मैं बताता हूँ", "मैं समझ गई, मैं बताती हूँ"),
    ("मैं आपको बताऊँगा और मदद करूंगा.", "मैं आपको बताऊँगी और मदद करूंगी."),
    ("मैं आ गया हूँ", "मैं आ गई हूँ"),
    ("वह आ रहा है और लिफ्ट बंद हो गया है", "वह आ रहा है और लिफ्ट बंद हो गया है"),
])
def test_asha_speaks_as_a_woman(wrong, right):
    assert feminine(wrong) == right
    for size in (1, 3, 7):
        words = Feminine()
        assert "".join(words.add(wrong[i:i + size]) for i in range(0, len(wrong), size)) + words.rest() == right


def test_fixed_lines_exist_in_both_languages_and_are_feminine():
    for texts in prompts.LINES.values():
        assert set(texts) == {"hi", "en"} and feminine(texts["hi"]) == texts["hi"]
        assert not any("\u0900" <= c <= "\u097f" for c in texts["en"])
    both = prompts.line("accepted", None, name="Meera")
    assert both.count("Meera") == 2


@pytest.mark.parametrize("text", [
    "Help is on the way.", "Please try to stay calm while the team reaches you.", "Don't worry help is coming soon.",
    "I am sending Deepak More to your lift.", "Someone will be there in ten minutes.", "Stay with me until the technician arrives.",
    "मदद जल्द ही पहुँच जाएगी।", "हमने आपके स्थान पर तुरंत सहायता भेज दी है।", "रवि पटिल नाम का तकनीशियन आपकी सहायता के लिए आ रहा है।",
    "टीम रास्ते में है", "वे पाँच मिनट में आएँगे",
])
def test_promises_of_help_are_spotted(text):
    assert speech.promises_help(text)


@pytest.mark.parametrize("text", [
    "Our staff have been alerted.", "I am so sorry to hear this, help has been alerted.", "Which building are you in?",
    "I cannot say when help will arrive.", "I have sent the details.", "How many people are inside the lift?",
    "Please stay calm and do not try to open the doors.", "हमारे staff को तुरंत सूचित कर दिया गया है।",
    "घबराइए मत, मैं अभी हमारे staff को बता रही हूँ.", "क्या किसी को चोट लगी है?", "मैंने आपकी शिकायत दर्ज कर ली है",
])
def test_true_sentences_are_left_alone(text):
    assert not speech.promises_help(text)


def test_only_the_false_part_of_a_reply_is_replaced():
    honest = speech.Honest(lambda: "Staff are alerted.")
    text = "Please stay calm, help is on the way. The team is coming. Which building is it?"
    said = "".join(honest.add(letter) for letter in text) + honest.rest()
    assert "way" not in said and "coming" not in said
    assert said.count("Staff are alerted.") == 1 and said.startswith("Please stay calm,") and said.endswith("Which building is it?")


def test_a_technician_may_be_named_once_asked():
    text = "I am sending Deepak More to look at your lift."
    assert speech.promises_help(text) and not speech.promises_help(text, technician_asked=True)
    assert speech.promises_help("The technician will reach you in 5 minutes.", technician_asked=True)
