"""Search over the owner's assistant conversations: titles and messages, ignoring case and accents."""

import sqlite3

from .text_fold import fold

QUERY_LIMIT = 200
RESULT_LIMIT = 100
SNIPPET = 80


def _snippet(text: str, wanted: str) -> str | None:
    """About 80 characters of the text around the first match, or None when the text does not hold it."""
    flat = " ".join(text.split())
    folded, origin = "", []
    for index, char in enumerate(flat):  # folding may change lengths, so each folded letter remembers its source
        piece = fold(char)
        folded += piece
        origin.extend([index] * len(piece))
    at = folded.find(wanted)
    if at < 0:
        return None
    first = max(0, origin[at] - SNIPPET // 2)
    last = min(len(flat), first + SNIPPET)
    first = max(0, last - SNIPPET)
    return ("…" if first else "") + flat[first:last].strip() + ("…" if last < len(flat) else "")


def search_conversations(connection: sqlite3.Connection, owner: str, query: str, limit: int = RESULT_LIMIT) -> list[dict]:
    wanted = fold(" ".join(query.split()))
    rows = connection.execute(
        "SELECT id, title, persona, created_at, updated_at FROM conversation WHERE owner = ? ORDER BY updated_at DESC, id DESC", (owner,)
    ).fetchall()
    found: list[dict] = []
    for row in rows:
        title_hit = wanted in fold(row["title"] or "")
        snippet = None
        for message in connection.execute("SELECT content FROM message WHERE conversation_id = ? ORDER BY id", (row["id"],)):
            snippet = _snippet(message["content"] or "", wanted)
            if snippet is not None:
                break
        if title_hit or snippet is not None:
            found.append({**dict(row), "snippet": snippet})
            if len(found) >= limit:
                break
    return found
