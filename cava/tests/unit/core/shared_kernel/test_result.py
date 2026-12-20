from cava.core.shared_kernel.result import Err, Ok, Result


def parse_positive(text: str) -> Result[int, str]:
    number = int(text)
    return Ok(number) if number > 0 else Err(f"{number} is not positive")


def test_values_with_equal_content_are_equal() -> None:
    assert Ok(1) == Ok(1)
    assert Err("boom") == Err("boom")
    success: Result[str, str] = Ok("x")
    assert success != Err("x")


def test_map_transforms_the_ok_value() -> None:
    assert Ok(2).map(lambda value: value * 10) == Ok(20)


def test_map_leaves_an_err_untouched() -> None:
    error: Err[str] = Err("boom")

    assert error.map(lambda value: value * 10) is error


def test_map_err_transforms_the_err_value() -> None:
    assert Err("boom").map_err(str.upper) == Err("BOOM")


def test_map_err_leaves_an_ok_untouched() -> None:
    success = Ok(2)

    assert success.map_err(str.upper) is success


def test_and_then_chains_the_next_step_on_ok() -> None:
    assert Ok("7").and_then(parse_positive) == Ok(7)
    assert Ok("-3").and_then(parse_positive) == Err("-3 is not positive")


def test_and_then_short_circuits_on_err() -> None:
    error: Err[str] = Err("earlier failure")

    assert error.and_then(parse_positive) is error


def test_results_destructure_with_match() -> None:
    def describe(result: Result[int, str]) -> str:
        match result:
            case Ok(value):
                return f"ok {value}"
            case Err(error):
                return f"err {error}"

    assert describe(parse_positive("5")) == "ok 5"
    assert describe(parse_positive("0")) == "err 0 is not positive"
