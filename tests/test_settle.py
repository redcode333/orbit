"""Sources that disagree, or a value nobody found: Orbit looks again, then asks."""

from datetime import date

from orbit.search import Page
from orbit.settle import Seen, decide_value, on_the_page

TODAY = date(2030, 6, 1)


def seen(value: object, url: str, day: str = "", official: bool = False, quote: str = "") -> Seen:
    text = str(value)
    quote = quote or text
    return Seen(value=text, quote=quote, url=url, date=day, official=official)


def test_sources_that_agree_settle_it() -> None:
    chosen = decide_value([seen(4, "a"), seen(4, "b")], TODAY, "number")
    assert chosen and chosen.value == "4"


def test_sources_that_disagree_do_not_settle_it_without_the_official_page() -> None:
    assert (
        decide_value([seen(4, "a", "2030-05-01"), seen(3, "b", "2030-05-20")], TODAY, "number")
        is None
    )
    assert decide_value([], TODAY, "number") is None


def test_the_official_page_settles_a_disagreement_and_the_newest_one_wins() -> None:
    old = seen(4, "old", "2029-01-01", official=True)
    new = seen(3, "new", "2030-05-01", official=True)
    other = seen(4, "blog", "2030-01-01")
    assert decide_value([old, new, other], TODAY, "number") == new


def test_an_official_page_older_than_a_page_that_differs_is_not_enough() -> None:
    official = seen(4, "gov", "2029-01-01", official=True)
    assert decide_value([official, seen(3, "news", "2030-05-01")], TODAY, "number") is None


def test_two_official_values_that_cannot_be_dated_apart_are_not_settled() -> None:
    pair = [seen(4, "a", official=True), seen(3, "b", "2030-05-01", official=True)]
    assert decide_value(pair, TODAY, "number") is None


def test_a_value_the_page_does_not_show_is_thrown_out() -> None:
    pages = [Page(title="Rates", url="https://a.example", content="The rate is **3.75%** today.")]
    real = seen(3.75, "https://a.example", quote="The rate is 3.75% today.")
    invented = [
        seen(5, "https://a.example", quote="The rate is 5% today."),
        seen(3.75, "https://nowhere.example", quote="The rate is 3.75% today."),
        seen(5, "https://a.example", quote="The rate is 3.75% today."),
    ]
    assert on_the_page([real, *invented], pages, "number") == [real]


def test_a_version_is_not_found_inside_a_longer_one() -> None:
    pages = [Page(title="t", url="u", content="Download Tool 3.14.2 now.")]
    quote = "Download Tool 3.14.2 now."
    whole, part = seen("3.14.2", "u", quote=quote), seen("3.1", "u", quote=quote)
    assert on_the_page([whole, part], pages, "text") == [whole]
    # And 3.10 is not 3.1, as two numbers would be.
    assert decide_value([seen("3.10", "a"), seen("3.1", "b")], TODAY, "text") is None


def test_a_date_is_matched_however_the_page_writes_it() -> None:
    pages = [Page(title="t", url="u", content="Entries close on 6 April 2030.")]
    quote = "Entries close on 6 April 2030."
    real, wrong = seen("2030-04-06", "u", quote=quote), seen("2030-04-07", "u", quote=quote)
    assert on_the_page([real, wrong], pages, "text") == [real]
