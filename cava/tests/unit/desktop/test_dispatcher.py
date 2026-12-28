from cava.desktop.dispatcher import Dispatcher, ImmediateDispatcher


def test_immediate_dispatcher_runs_the_work_then_hands_over_the_result() -> None:
    order: list[str] = []
    received: list[int] = []

    def work() -> int:
        order.append("work")
        return 42

    def done(value: int) -> None:
        order.append("done")
        received.append(value)

    ImmediateDispatcher().run_in_background(work, done)

    assert order == ["work", "done"]
    assert received == [42]


def test_immediate_dispatcher_satisfies_the_port() -> None:
    dispatcher: Dispatcher = ImmediateDispatcher()
    results: list[str] = []
    dispatcher.run_in_background(lambda: "x", results.append)
    assert results == ["x"]
