from datetime import date, datetime

from pytest_bdd import given, parsers, scenarios, then, when

from cava.core.shared_kernel.business_calendar import BusinessCalendar

scenarios("business_calendar.feature")

DATE_FORMAT = "%a %d %b %Y"


def parse_day(text: str) -> date:
    day = datetime.strptime(text, DATE_FORMAT).date()
    assert day.strftime("%a") == text[:3], f"{text} does not fall on {text[:3]}"
    return day


@given(parsers.parse("the collection date {text}"), target_fixture="collection_date")
def collection_date(text: str) -> date:
    return parse_day(text)


@when(parsers.parse("{business_days:d} business days are added"), target_fixture="resulting_date")
def add_business_days(collection_date: date, business_days: int) -> date:
    return BusinessCalendar().add_business_days(collection_date, business_days)


@then(parsers.parse("the date is {text}"))
def the_date_is(resulting_date: date, text: str) -> None:
    assert resulting_date == parse_day(text)
