import pytest

from app.services.normalizer import correct, normalize


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("millk", "milk"),
        ("MILLK ", "milk"),
        ("  Millk\t", "milk"),
    ],
)
def test_typo_is_corrected(raw: str, expected: str) -> None:
    assert correct(raw) == (expected, True)


def test_known_phrase_is_left_unchanged() -> None:
    assert correct("amul butter") == ("amul butter", False)


@pytest.mark.parametrize(
    "raw",
    [
        "amul taaza",
        "iphone charger",
        "dettol",
        "bournvita",
        "red label",
        "maggi noodles",
    ],
)
def test_ambiguous_or_valid_queries_are_left_untouched(raw: str) -> None:
    assert correct(raw) == (normalize(raw), False)


@pytest.mark.parametrize("raw", ["", "   ", "\t\n "])
def test_empty_input(raw: str) -> None:
    assert normalize(raw) == ""
    assert correct(raw) == ("", False)
