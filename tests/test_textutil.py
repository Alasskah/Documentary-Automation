import pytest

from docuauto.brain.textutil import (find_cliches, numbers_in, parse_json_reply, quote_in_text, quoted_passages,
                                     word_count)
from docuauto.errors import BrainError

TEXT = 'Her logbook records that "the lamp went dark at ten past nine". It was completed in 1871 after years.'


def test_quote_found_ignoring_case_spacing_and_curly_quotes():
    assert quote_in_text("THE LAMP  went dark\nat ten past nine", TEXT)
    assert quote_in_text("It was completed in 1871", TEXT.replace('"', "“"))


def test_quote_rejects_missing_short_and_empty():
    assert not quote_in_text("the lamp never went dark", TEXT)
    assert not quote_in_text("1871", TEXT)             # too short to prove anything
    assert not quote_in_text("", TEXT)
    assert not quote_in_text("...", TEXT)


def test_ellipsis_pieces_must_appear_in_order():
    assert quote_in_text("the lamp went dark ... completed in 1871", TEXT)             # right order
    assert not quote_in_text("completed in 1871 ... the lamp went dark", TEXT)        # wrong order
    assert quote_in_text("Her logbook records ... ten past nine", TEXT)


def test_numbers_and_quotes_helpers():
    assert numbers_in("In 1,871 and 3.5 and 40") == {"1871", "3.5", "40"}
    assert quoted_passages('He said "this is a long enough quote" and "short"') == ["this is a long enough quote"]
    assert word_count("It's a well-known fact, 1871.") == 5


def test_cliche_detection():
    assert find_cliches("Let's dive in, and buckle up!") == ["let's dive", "buckle up"]
    assert find_cliches("A plain sentence.") == []


def test_json_reply_parsing():
    assert parse_json_reply('```json\n{"a": 1}\n```') == {"a": 1}
    with pytest.raises(BrainError, match="not valid JSON"):
        parse_json_reply("Sure! Here you go")


def test_spelled_out_numbers_normalise_to_digits():
    from docuauto.brain.textutil import number_words_in
    assert number_words_in("for nineteen years") == ({"19"}, set())
    assert number_words_in("twenty-one men and two dogs") == ({"21"}, {"2"})
    assert number_words_in("one of them; no one knew") == (set(), set())      # 'one' is ignored on purpose
    assert number_words_in("two hundred") == ({"100"}, {"2"})
