"""BERT uncased WordPiece tokenizer. Standard library only; the vocabulary is supplied by the caller."""

import unicodedata
from collections.abc import Sequence

CLS_TOKEN = "[CLS]"
SEP_TOKEN = "[SEP]"
UNK_TOKEN = "[UNK]"
MAX_TOKENS = 64
MAX_WORD_CHARS = 100
_CONTINUATION = "##"
_CJK_RANGES = (
    (0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF), (0x20000, 0x2A6DF), (0x2A700, 0x2B81F),
    (0x2B820, 0x2CEAF), (0x2F800, 0x2FA1F),
)  # fmt: skip


def _is_punctuation(char: str) -> bool:
    code = ord(char)
    if 33 <= code <= 47 or 58 <= code <= 64 or 91 <= code <= 96 or 123 <= code <= 126:
        return True
    return unicodedata.category(char).startswith("P")


def _is_cjk(char: str) -> bool:
    code = ord(char)
    return any(low <= code <= high for low, high in _CJK_RANGES)


def _words(text: str) -> list[str]:
    """Lower-cased words; punctuation and CJK characters are words of their own."""
    words: list[str] = []
    current: list[str] = []
    for char in unicodedata.normalize("NFD", text.lower()):
        if char.isspace():
            if current:
                words.append("".join(current))
                current = []
        elif unicodedata.category(char) in ("Cc", "Cf", "Mn"):
            continue
        elif _is_punctuation(char) or _is_cjk(char):
            if current:
                words.append("".join(current))
                current = []
            words.append(char)
        else:
            current.append(char)
    if current:
        words.append("".join(current))
    return words


class WordPieces:
    """Maps text to token ids: [CLS] + pieces + [SEP], at most MAX_TOKENS long."""

    def __init__(self, vocabulary: Sequence[str]) -> None:
        self._ids = {token: index for index, token in enumerate(vocabulary)}
        for special in (CLS_TOKEN, SEP_TOKEN, UNK_TOKEN):
            if special not in self._ids:
                raise ValueError(f"vocabulary has no {special} token")
        self._cls = self._ids[CLS_TOKEN]
        self._sep = self._ids[SEP_TOKEN]
        self._unk = self._ids[UNK_TOKEN]

    def ids(self, text: str) -> list[int]:
        body: list[int] = []
        for word in _words(text):
            body.extend(self._word_ids(word))
        return [self._cls, *body[: MAX_TOKENS - 2], self._sep]

    def _word_ids(self, word: str) -> list[int]:
        if len(word) > MAX_WORD_CHARS:
            return [self._unk]
        pieces: list[int] = []
        start = 0
        while start < len(word):
            end = self._longest_piece(word, start)
            if end is None:
                return [self._unk]
            pieces.append(self._ids[word[start:end] if start == 0 else _CONTINUATION + word[start:end]])
            start = end
        return pieces

    def _longest_piece(self, word: str, start: int) -> int | None:
        """End index of the longest vocabulary piece starting at ``start``; None when there is none."""
        for end in range(len(word), start, -1):
            piece = word[start:end] if start == 0 else _CONTINUATION + word[start:end]
            if piece in self._ids:
                return end
        return None
