from asha import without_brackets


def test_notes_in_brackets_are_not_spoken_even_when_split_across_pieces():
    said, inside = "", 0
    for piece in ["कौन सी लिफ्ट है? (Wait", "ing for ", "response) ठीक है", " [note]."]:
        kept, inside = without_brackets(piece, inside)
        said += kept
    assert said == "कौन सी लिफ्ट है?  ठीक है ."
    assert inside == 0
