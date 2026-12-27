from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from cava.core.collection.domain.collection_run import CollectionRun, CollectionRunId, RunStatus
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.source import SourceId
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE

SOURCE = SourceId("terabyte")
START = datetime(2026, 12, 27, 11, 0, tzinfo=UTC)
END = START + timedelta(minutes=5)
TIMEOUT = ConnectorFailure(FailureKind.TIMEOUT, "slow page")
UNREADABLE = ConnectorFailure(FailureKind.UNREADABLE, "no price")


def run_with(reads: str) -> CollectionRun:
    """One letter per read: s for succeeded, f for failed."""
    run = CollectionRun.start(SOURCE, START)
    for read in reads:
        run = run.read_succeeded() if read == "s" else run.read_failed(TIMEOUT)
    return run


def test_a_started_run_is_running_in_sao_paulo_time() -> None:
    run = CollectionRun.start(SOURCE, START)

    assert (run.status, run.failed_reads, run.failure, run.finished_at) == (RunStatus.RUNNING, 0, None, None)
    assert run.started_at.tzinfo is BUSINESS_TIME_ZONE


@pytest.mark.parametrize(
    ("reads", "must_stop"),
    [("", False), ("ff", False), ("fff", True), ("sfff", True), ("ffsf", False), ("ffsff", False), ("ffsfff", True)],
)
def test_a_run_must_stop_after_three_failed_reads_in_a_row(reads: str, must_stop: bool) -> None:
    assert run_with(reads).must_stop is must_stop


@pytest.mark.parametrize(
    ("reads", "status"),
    [
        ("", RunStatus.COMPLETED),
        ("s", RunStatus.COMPLETED),
        ("sf", RunStatus.COMPLETED),
        ("fs", RunStatus.COMPLETED),
        ("sff", RunStatus.COMPLETED),
        ("ffsff", RunStatus.COMPLETED),
        ("f", RunStatus.FAILED),
        ("ff", RunStatus.FAILED),
        ("sfff", RunStatus.FAILED),
    ],
)
def test_the_reads_decide_how_a_run_finishes(reads: str, status: RunStatus) -> None:
    finished = run_with(reads).finish(END)

    assert finished.status is status
    assert finished.failed_reads == reads.count("f")
    assert finished.finished_at == END
    assert finished.failure == (TIMEOUT if status is RunStatus.FAILED else None)


def run_with_pages(reads: str) -> CollectionRun:
    """One character per read: s for succeeded, - for a failure with no page, any other for the page that failed."""
    run = CollectionRun.start(SOURCE, START)
    for read in reads:
        page = None if read == "-" else read
        run = run.read_succeeded() if read == "s" else run.read_failed(replace(UNREADABLE, page=page))
    return run


@pytest.mark.parametrize(
    ("reads", "must_stop"),
    [
        ("aaa", False),
        ("aaaaaaa", False),
        ("aab", False),
        ("aabbcc", True),
        ("abc", True),
        ("asbc", False),
        ("aasaab", False),  # after a success, the page counts again, once
        ("absbcd", True),
        ("---", True),
        ("aa--", True),
        ("a-a", True),  # a failure with no page always counts
    ],
)
def test_the_same_page_failing_again_is_not_a_new_sign(reads: str, must_stop: bool) -> None:
    run = run_with_pages(reads)

    assert run.must_stop is must_stop
    assert run.failed_reads == len(reads.replace("s", ""))


def test_a_run_whose_only_page_failed_fails() -> None:
    finished = run_with_pages("aaaa").finish(END)

    assert (finished.status, finished.failed_reads) == (RunStatus.FAILED, 4)


def test_the_page_of_a_failure_is_not_compared() -> None:
    assert replace(TIMEOUT, page="a") == TIMEOUT
    assert TIMEOUT.page is None


def test_a_failed_run_names_its_last_failed_read() -> None:
    run = CollectionRun.start(SOURCE, START).read_failed(TIMEOUT).read_failed(UNREADABLE)

    assert run.finish(END).failure == UNREADABLE


def test_an_exception_fails_a_run_whose_reads_succeeded() -> None:
    crash = ConnectorFailure(FailureKind.UNEXPECTED, "TimeoutError")

    failed = run_with("ss").fail(crash, END)

    assert (failed.status, failed.failure, failed.finished_at) == (RunStatus.FAILED, crash, END)


@pytest.mark.parametrize(
    "act",
    [
        lambda run: run.read_succeeded(),
        lambda run: run.read_failed(TIMEOUT),
        lambda run: run.finish(END),
        lambda run: run.fail(TIMEOUT, END),
    ],
)
def test_a_finished_run_accepts_nothing_more(act: Callable[[CollectionRun], CollectionRun]) -> None:
    finished = run_with("s").finish(END)

    with pytest.raises(ValueError, match="already completed"):
        act(finished)


@pytest.mark.parametrize(
    ("status", "failed_reads", "failure", "finished_at"),
    [
        (RunStatus.RUNNING, -1, None, None),
        (RunStatus.RUNNING, 0, None, END),
        (RunStatus.COMPLETED, 0, None, None),
        (RunStatus.COMPLETED, 0, TIMEOUT, END),
        (RunStatus.FAILED, 1, None, END),
        (RunStatus.RUNNING, 1, TIMEOUT, None),
    ],
)
def test_contradictory_runs_are_rejected(
    status: RunStatus, failed_reads: int, failure: ConnectorFailure | None, finished_at: datetime | None
) -> None:
    with pytest.raises(ValueError, match="cannot have"):
        CollectionRun(CollectionRunId.new(), SOURCE, START, status, failed_reads, failure, finished_at)


def test_a_naive_start_is_rejected() -> None:
    with pytest.raises(ValueError, match="naive"):
        CollectionRun.start(SOURCE, datetime(2026, 12, 27, 8, 0))


HUMAN_CHECK = ConnectorFailure(FailureKind.HUMAN_CHECK, "asked for a human check")


@pytest.mark.parametrize("reads", ["", "s", "ss", "f", "ff", "sf", "fs"])
def test_the_first_human_check_ends_the_run_as_failed(reads: str) -> None:
    before = run_with(reads)
    assert (before.must_stop, before.met_human_check) == (False, False)

    run = before.read_failed(HUMAN_CHECK)

    assert (run.must_stop, run.met_human_check) == (True, True)
    finished = run.finish(END)
    assert (finished.status, finished.failure, finished.met_human_check) == (RunStatus.FAILED, HUMAN_CHECK, True)
    assert finished.failed_reads == reads.count("f") + 1


@pytest.mark.parametrize("reads", ["s", "sf", "f", "fff"])
def test_a_run_without_a_human_check_did_not_meet_one(reads: str) -> None:
    assert not run_with(reads).met_human_check
    assert not run_with(reads).finish(END).met_human_check


@pytest.mark.parametrize(("reads", "read_anything"), [("", False), ("s", True), ("f", True), ("sf", True)])
def test_a_run_knows_whether_it_read_anything(reads: str, read_anything: bool) -> None:
    assert run_with(reads).read_anything is read_anything
    assert run_with(reads).finish(END).read_anything is read_anything
