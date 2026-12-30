import os
from pathlib import Path

import pytest

from app.ingestion.word_pieces import MAX_TOKENS, WordPieces

REAL_MODEL_DIR = os.environ.get("FINSIGHT_TEST_EMBEDDING_MODEL_DIR", "")

# Ids: [PAD]=0 [UNK]=1 [CLS]=2 [SEP]=3 un=4 ##aff=5 ##able=6 play=7 ##ing=8 ##s=9 !=10 ,=11 -=12
# a=13 b=14 中=15
SMALL = [
    "[PAD]", "[UNK]", "[CLS]", "[SEP]", "un", "##aff", "##able", "play", "##ing", "##s", "!", ",", "-",
    "a", "b", "中",
]  # fmt: skip
CLS, UNK, SEP = 2, 1, 3


@pytest.fixture
def small() -> WordPieces:
    return WordPieces(SMALL)


def test_greedy_longest_match_with_continuation_pieces(small):
    assert small.ids("Unaffable!") == [CLS, 4, 5, 6, 10, SEP]


def test_text_is_lower_cased_before_matching(small):
    assert small.ids("PLAYING") == [CLS, 7, 8, SEP]


def test_combining_marks_are_dropped(small):
    assert small.ids("Plày") == [CLS, 7, SEP]


def test_word_with_an_unmatchable_part_is_unknown_as_a_whole(small):
    assert small.ids("playz") == [CLS, UNK, SEP]


def test_control_characters_vanish_and_tabs_separate_words(small):
    assert small.ids("pla\x00y") == [CLS, 7, SEP]
    assert small.ids("play\tplaying") == [CLS, 7, 7, 8, SEP]


def test_every_punctuation_character_is_a_word_of_its_own(small):
    assert small.ids("a,b-a") == [CLS, 13, 11, 14, 12, 13, SEP]


def test_underscore_counts_as_punctuation(small):
    assert small.ids("a_b") == [CLS, 13, UNK, 14, SEP]


def test_cjk_characters_are_separate_words(small):
    assert small.ids("中a") == [CLS, 15, 13, SEP]


def test_empty_and_blank_text_give_only_the_special_tokens(small):
    assert small.ids("") == [CLS, SEP]
    assert small.ids("   ") == [CLS, SEP]


def test_word_longer_than_100_characters_is_unknown(small):
    assert small.ids("a" * 101) == [CLS, UNK, SEP]


def test_output_is_capped_at_max_tokens_and_keeps_both_specials(small):
    ids = small.ids("a " * 100)
    assert len(ids) == MAX_TOKENS
    assert ids[0] == CLS and ids[-1] == SEP


def test_missing_special_token_is_rejected():
    with pytest.raises(ValueError):
        WordPieces(["a", "b"])


@pytest.mark.skipif(not REAL_MODEL_DIR, reason="set FINSIGHT_TEST_EMBEDDING_MODEL_DIR to run")
def test_real_vocabulary_splits_plain_english_words():
    vocab = (Path(REAL_MODEL_DIR) / "vocab.txt").read_text(encoding="utf-8").split("\n")
    ids = WordPieces(vocab).ids("Happy person")
    assert ids == [vocab.index("[CLS]"), vocab.index("happy"), vocab.index("person"), vocab.index("[SEP]")]
