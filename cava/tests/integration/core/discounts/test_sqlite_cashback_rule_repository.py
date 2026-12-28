from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from cava.app.database import create_database_engine, upgrade_database
from cava.core.discounts.application.ports.cashback_rule_repository import KnownProvider
from cava.core.discounts.domain.cashback_provider import CashbackProviderSwitch
from cava.core.discounts.domain.cashback_rule import CashbackKind, CashbackOrigin, CashbackRule, CashbackRuleId
from cava.core.discounts.infrastructure.persistence.sqlite_cashback_rule_repository import (
    SqliteCashbackRuleRepository,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)
LAST_DAY = datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=BUSINESS_TIME_ZONE)


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return engine


@pytest.fixture
def repository(engine: Engine) -> SqliteCashbackRuleRepository:
    return SqliteCashbackRuleRepository(engine)


def rule(source: str = "Kabum", provider: str = "Méliuz", version: int = 1, **changes: object) -> CashbackRule:
    terms: dict[str, object] = {
        "rule_id": CashbackRuleId.new(),
        "source": source,
        "provider": provider,
        "kind": CashbackKind.PORTAL,
        "percent": Decimal("3"),
        "origin": CashbackOrigin.MANUAL,
        "version": version,
        "created_at": NOW + timedelta(minutes=version),
    }
    return CashbackRule(**(terms | changes))  # type: ignore[arg-type]


def test_a_rule_round_trips_with_money_and_instants_exactly(repository: SqliteCashbackRuleRepository) -> None:
    stored = rule(
        percent=Decimal("2.50"),
        cap=Money.of("100.00"),
        minimum=Money.of("500.00"),
        valid_until=LAST_DAY,
        void_with_outside_coupons=True,
        origin=CashbackOrigin.PORTAL,
    )

    repository.apply((), (stored,))

    assert repository.current("Kabum", "Méliuz") == stored
    assert repository.all_for_listing(include_history=False) == (stored,)


def test_a_rule_with_no_optional_terms_round_trips(repository: SqliteCashbackRuleRepository) -> None:
    stored = rule()

    repository.apply((), (stored,))

    [back] = repository.all_for_listing(include_history=True)
    assert back == stored
    assert (back.cap, back.minimum, back.valid_until, back.ended_at) == (None, None, None, None)


def test_money_and_instants_are_stored_as_text(engine: Engine, repository: SqliteCashbackRuleRepository) -> None:
    repository.apply((), (rule(percent=Decimal("2.5"), cap=Money.of("100.00"), valid_until=LAST_DAY),))

    with engine.connect() as connection:
        row = connection.execute(
            text("SELECT percent, cap, valid_until, created_at, void_with_outside_coupons FROM cashback_rules")
        ).one()
        types = connection.execute(
            text("SELECT typeof(percent), typeof(cap), typeof(valid_until), typeof(created_at) FROM cashback_rules")
        ).one()

    assert row.percent == "2.5"
    assert row.cap == "100.00"
    assert row.void_with_outside_coupons == 0
    assert set(types) == {"text"}
    assert row.created_at.endswith("+00:00")
    assert row.valid_until.startswith("2027-01-01T02:59:59")


def test_the_provider_is_looked_up_trimmed_and_case_insensitive(repository: SqliteCashbackRuleRepository) -> None:
    repository.apply((), (rule(provider="Méliuz"),))

    assert repository.current("Kabum", " MÉLIUZ ") is not None
    assert repository.last_version("Kabum", "méliuz") == 1
    assert repository.known_provider("  méliuz") == KnownProvider("Méliuz", CashbackKind.PORTAL)
    assert repository.known_provider("Cuponomia") is None


def test_known_provider_gives_the_first_entered_spelling_and_the_kind(
    repository: SqliteCashbackRuleRepository,
) -> None:
    repository.apply((), (rule("Kabum", "Kabum", kind=CashbackKind.SOURCE_PROGRAM, percent=Decimal(1)),))

    assert repository.known_provider("KABUM") == KnownProvider("Kabum", CashbackKind.SOURCE_PROGRAM)


def test_ending_a_version_and_adding_the_next_happen_together_and_both_stay(
    repository: SqliteCashbackRuleRepository,
) -> None:
    first = rule()
    repository.apply((), (first,))
    second = rule(version=2, percent=Decimal("4"))
    closed_at = NOW + timedelta(days=1)

    repository.apply(((first.rule_id, closed_at),), (second,))

    assert repository.all_for_listing(include_history=True) == (first.ended(closed_at), second)
    assert repository.all_for_listing(include_history=False) == (second,)
    assert repository.current("Kabum", "Méliuz") == second
    assert repository.last_version("Kabum", "Méliuz") == 2
    assert repository.last_version("Pichau", "Méliuz") == 0


def test_ending_an_ended_version_again_keeps_its_first_end(repository: SqliteCashbackRuleRepository) -> None:
    first = rule()
    repository.apply((), (first,))
    repository.apply(((first.rule_id, NOW + timedelta(days=1)),), ())

    repository.apply(((first.rule_id, NOW + timedelta(days=9)),), ())

    [only] = repository.all_for_listing(include_history=True)
    assert only.ended_at == NOW + timedelta(days=1)
    assert repository.current("Kabum", "Méliuz") is None


def test_a_failed_write_changes_nothing(repository: SqliteCashbackRuleRepository) -> None:
    first = rule()
    repository.apply((), (first,))

    with pytest.raises(IntegrityError):
        repository.apply(((first.rule_id, NOW + timedelta(days=1)),), (rule(version=1, percent=Decimal("9")),))

    assert repository.all_for_listing(include_history=True) == (first,)


def test_two_current_versions_of_one_pair_are_refused(repository: SqliteCashbackRuleRepository) -> None:
    repository.apply((), (rule(),))

    with pytest.raises(IntegrityError):
        repository.apply((), (rule(version=2, provider="MÉLIUZ"),))

    assert len(repository.all_for_listing(include_history=True)) == 1


def test_the_same_pair_may_have_several_ended_versions_and_one_current(
    repository: SqliteCashbackRuleRepository,
) -> None:
    ids: list[CashbackRuleId] = []
    for version in (1, 2, 3):
        added = rule(version=version, percent=Decimal(version))
        previous = ids[-1:]
        repository.apply(tuple((previous_id, NOW + timedelta(days=version)) for previous_id in previous), (added,))
        ids.append(added.rule_id)

    assert [r.version for r in repository.all_for_listing(include_history=True)] == [1, 2, 3]
    assert [r.version for r in repository.all_for_listing(include_history=False)] == [3]


def test_the_version_of_a_pair_cannot_repeat(repository: SqliteCashbackRuleRepository) -> None:
    first = rule()
    repository.apply((), (first,))
    repository.apply(((first.rule_id, NOW + timedelta(days=1)),), ())

    with pytest.raises(IntegrityError):
        repository.apply((), (rule(version=1),))


def test_the_listing_is_ordered_by_source_provider_then_version(repository: SqliteCashbackRuleRepository) -> None:
    first = rule("Pichau", "Méliuz")
    repository.apply((), (first, rule("Kabum", "Méliuz"), rule("Kabum", "Cuponomia"), rule("Terabyte", "Cuponomia")))
    repository.apply(((first.rule_id, NOW),), (rule("Pichau", "Méliuz", version=2),))

    listed = [(r.source, r.provider, r.version) for r in repository.all_for_listing(include_history=True)]

    assert listed == [
        ("Kabum", "Cuponomia", 1),
        ("Kabum", "Méliuz", 1),
        ("Pichau", "Méliuz", 1),
        ("Pichau", "Méliuz", 2),
        ("Terabyte", "Cuponomia", 1),
    ]


def test_current_for_returns_only_the_current_versions_of_the_asked_sources(
    repository: SqliteCashbackRuleRepository,
) -> None:
    old = rule("Kabum", "Méliuz")
    repository.apply((), (old, rule("Pichau", "Méliuz"), rule("Terabyte", "Méliuz")))
    repository.apply(((old.rule_id, NOW),), (rule("Kabum", "Méliuz", version=2, percent=Decimal(5)),))

    current = repository.current_for({"Kabum", "Pichau"})

    assert [(r.source, r.version) for r in current] == [("Kabum", 2), ("Pichau", 1)]
    assert repository.current_for(set()) == ()
    assert repository.current_for({"Nowhere"}) == ()


def test_a_provider_with_no_switch_row_is_enabled_in_the_joined_read(repository: SqliteCashbackRuleRepository) -> None:
    repository.apply((), (rule(), rule("Pichau", "Cuponomia")))

    assert [(r.provider, enabled) for r, enabled in repository.current_with_switches({"Kabum", "Pichau"})] == [
        ("Méliuz", True),
        ("Cuponomia", True),
    ]
    assert repository.switch_for("Méliuz") is None
    assert repository.switches() == ()


def test_a_switch_is_stored_and_read_back_with_the_joined_flags(repository: SqliteCashbackRuleRepository) -> None:
    repository.apply((), (rule(), rule("Pichau", "Cuponomia")))
    off = CashbackProviderSwitch("Méliuz", False, NOW)

    repository.record_switch(off)

    assert repository.switch_for(" MÉLIUZ ") == off
    assert repository.switches() == (off,)
    flags = {r.provider: enabled for r, enabled in repository.current_with_switches({"Kabum", "Pichau"})}
    assert flags == {"Méliuz": False, "Cuponomia": True}


def test_switching_again_updates_the_row_and_appends_every_change_to_the_log(
    engine: Engine, repository: SqliteCashbackRuleRepository
) -> None:
    repository.apply((), (rule(),))
    repository.record_switch(CashbackProviderSwitch("Méliuz", False, NOW))
    on = CashbackProviderSwitch("méliuz", True, NOW + timedelta(hours=1))

    repository.record_switch(on)

    assert repository.switches() == (on,)
    with engine.connect() as connection:
        log = connection.execute(text("SELECT provider_key, enabled FROM cashback_provider_changes ORDER BY id")).all()
    assert [(row.provider_key, row.enabled) for row in log] == [("méliuz", 0), ("méliuz", 1)]


def test_switching_off_touches_no_rule_and_no_version(repository: SqliteCashbackRuleRepository) -> None:
    before = (rule(), rule("Pichau"))
    repository.apply((), before)

    repository.record_switch(CashbackProviderSwitch("Méliuz", False, NOW))

    assert repository.all_for_listing(include_history=True) == before


def test_the_repository_has_no_way_to_delete_a_rule() -> None:
    assert not [name for name in dir(SqliteCashbackRuleRepository) if "delete" in name or "remove" in name]


def test_the_table_refuses_a_row_that_breaks_the_unique_current_index_even_by_raw_sql(engine: Engine) -> None:
    insert = (
        "INSERT INTO cashback_rules (id, source, provider, provider_key, kind, percent, void_with_outside_coupons,"
        " origin, version, created_at) VALUES (:id, 'Kabum', 'Méliuz', 'méliuz', 'portal', '3', 0, 'manual', :v, 'x')"
    )
    with engine.begin() as connection:
        connection.execute(text(insert), {"id": "1", "v": 1})
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(insert), {"id": "2", "v": 2})
