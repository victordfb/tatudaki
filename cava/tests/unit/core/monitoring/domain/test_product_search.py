import pytest

from cava.core.monitoring.domain.product_search import search_text_of


def test_brand_and_model_come_first() -> None:
    assert search_text_of("Ryzen 5", brand="AMD", model="7600", mpn="100-1", gtins=("00730143314442",)) == "AMD 7600"


def test_brand_and_mpn_are_used_when_there_is_no_model() -> None:
    assert search_text_of("Ryzen 5", brand="AMD", mpn="100-1", gtins=("00730143314442",)) == "AMD 100-1"


def test_a_padded_ean_13_is_searched_without_its_padding_zero() -> None:
    assert search_text_of("Ryzen 5", gtins=("00730143314442",)) == "0730143314442"


def test_a_gtin_that_does_not_start_with_zero_is_kept_whole() -> None:
    assert search_text_of("Ryzen 5", gtins=("14006381333938",)) == "14006381333938"


def test_a_13_digit_gtin_is_kept_whole() -> None:
    assert search_text_of("Ryzen 5", gtins=("0730143314442",)) == "0730143314442"


def test_the_first_gtin_is_the_one_searched() -> None:
    assert search_text_of("Ryzen 5", gtins=("00730143314442", "04006381333931")) == "0730143314442"


def test_the_name_is_the_last_resort_and_is_stripped() -> None:
    assert search_text_of("  Ryzen 5 7600  ") == "Ryzen 5 7600"


@pytest.mark.parametrize("brand", [None, "", "   "])
def test_a_model_without_a_usable_brand_falls_through(brand: str | None) -> None:
    assert search_text_of("Ryzen 5", brand=brand, model="7600") == "Ryzen 5"


def test_blank_model_and_mpn_fall_through_to_the_gtin() -> None:
    assert search_text_of("Ryzen 5", brand="AMD", model=" ", mpn="", gtins=("00730143314442",)) == "0730143314442"


def test_brand_and_model_are_stripped() -> None:
    assert search_text_of("Ryzen 5", brand=" AMD ", model=" 7600 ") == "AMD 7600"
