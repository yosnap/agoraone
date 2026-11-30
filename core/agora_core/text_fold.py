"""Text folding shared by every search: case-insensitive and blind to accents."""

import unicodedata


def fold(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", value.casefold()) if unicodedata.category(c) != "Mn")
