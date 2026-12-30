"""Results in words."""

from orbit.plain import answer, plain


def test_each_name_has_its_own_line() -> None:
    assert answer({"Ravi": 100, "total_paid": 1800.5}) == "\n  Ravi: 100\n  total paid: 1800.50"


def test_empty_things_are_left_out() -> None:
    item: dict[str, object] = {"consumers": [], "name": "naan", "price": 300, "is_meat": False}
    assert plain({"items": [item]}) == "items (name naan, price 300, is meat no)"
