"""Folding text for matching, without losing how the person wrote it.

People type on phones: "izmērs" and "izmers", "Ёлка" and "елка", "COS" and "cos" must all match
the same keyword. Matching therefore runs on a *folded* copy (casefolded, diacritics removed).
Values, though, are saved the way the person wrote them ("Pappus", "Džemperis"), so every folded
character remembers where it came from and :meth:`Folded.original` hands back the original span.
"""

from __future__ import annotations

import unicodedata

_INVISIBLE = {"Cc", "Cf"}


def fold_char(ch: str) -> str:
    """One character, casefolded with combining marks removed (may yield 0..n characters)."""
    decomposed = unicodedata.normalize("NFD", ch.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def fold(text: str) -> str:
    """The matching form of a string: casefolded, no diacritics (ā→a, š→s, ё→е, й→и)."""
    return "".join(fold_char(c) for c in text)


def normalise(raw: str) -> str:
    """Tidy a message before parsing: newlines → ", ", control characters dropped, spaces collapsed.

    Newlines become commas so a brand list typed one per line reads exactly like a
    comma-separated one.
    """
    text = (raw or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [" ".join(line.split()) for line in text.split("\n")]
    joined = ", ".join(line for line in lines if line)
    cleaned = "".join(ch for ch in joined if unicodedata.category(ch) not in _INVISIBLE)
    return " ".join(cleaned.split())


class Folded:
    """A message folded for matching that can return any span in the user's own spelling."""

    __slots__ = ("raw", "text", "_origin")

    def __init__(self, raw: str) -> None:
        self.raw = raw
        chars: list[str] = []
        origin: list[int] = []
        for index, ch in enumerate(raw):
            for folded in fold_char(ch):
                chars.append(folded)
                origin.append(index)
        self.text = "".join(chars)
        self._origin = origin

    def original(self, start: int, end: int | None = None) -> str:
        """The raw text behind folded positions ``[start, end)``."""
        end = len(self.text) if end is None else end
        if start >= end or start >= len(self.text):
            return ""
        first = self._origin[start]
        last = self._origin[end - 1] + 1
        return self.raw[first:last]
