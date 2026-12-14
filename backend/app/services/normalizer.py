from rapidfuzz import fuzz, process
from rapidfuzz.distance import Levenshtein

from app.data.lexicon import LEXICON

_WHOLE_SCORE_CUTOFF = 85.0
_TOKEN_SCORE_CUTOFF = 80.0
_MAX_EDIT_DISTANCE = 2


def normalize(query: str) -> str:
    """Trim, collapse internal whitespace and lowercase."""
    return " ".join(query.split()).lower()


def correct(query: str) -> tuple[str, bool]:
    """Return (corrected_query, changed) using the grocery lexicon.

    Platforms already do their own fuzzy matching, so only clear typos are
    fixed here; over-correcting invents products (for example "taaza" must
    never become "atta").
    """
    normalized = normalize(query)
    if not normalized:
        return "", False

    match = process.extractOne(
        normalized, LEXICON, scorer=fuzz.ratio, score_cutoff=_WHOLE_SCORE_CUTOFF
    )
    if match is not None:
        candidate = match[0]
        if candidate == normalized:
            return normalized, False
        if Levenshtein.distance(normalized, candidate) <= _MAX_EDIT_DISTANCE:
            return candidate, True

    tokens = normalized.split()
    if len(tokens) < 2:
        return normalized, False

    changed = False
    for index in range(min(2, len(tokens))):
        token = tokens[index]
        if len(token) < 3 or token in LEXICON:
            continue

        token_match = process.extractOne(
            token, LEXICON, scorer=fuzz.ratio, score_cutoff=_TOKEN_SCORE_CUTOFF
        )
        if token_match is None:
            continue

        candidate = token_match[0]
        if candidate == token:
            continue
        if (
            Levenshtein.distance(token, candidate) <= _MAX_EDIT_DISTANCE
            and abs(len(token) - len(candidate)) <= 1
        ):
            tokens[index] = candidate
            changed = True

    if changed:
        return " ".join(tokens), True
    return normalized, False
