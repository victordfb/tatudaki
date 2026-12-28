"""The list rules of the evaluator: BR-MON-8 (R2), BR-MON-10 (R5) and the de-duplication of BR-MON-12 (R6)."""

import logging
from collections.abc import Mapping
from uuid import UUID, uuid7

import pytest

from cava.core.watchlists.application.commands.evaluate_watchlist_alerts import AlertAction
from cava.core.watchlists.application.ports.alert_gateway import PayloadValue
from cava.core.watchlists.application.ports.saved_list_plans import PlanRecord
from cava.core.watchlists.domain.list_reference import ReferenceKind
from cava.core.watchlists.infrastructure.in_memory import FakeAlertGateway
from tests.monitoring_world import sao_paulo
from tests.watchlists_world import LIST_ID, LIST_NAME, EvaluatorWorld, a_plan, coupon, money

CHEAPER = "list_cheaper"
COUPON = "coupon_lowers_list"
SUBJECT = str(LIST_ID)
MONDAY = sao_paulo(21, 8)
TUESDAY = sao_paulo(22, 8)
TODAY = sao_paulo(28, 8)


def world_with_reference(reference: str, *plans: PlanRecord) -> EvaluatorWorld:
    world = EvaluatorWorld()
    world.saved_list(*plans)
    world.reference(reference)
    return world


class TestListCheaper:
    def test_three_and_a_half_percent_raises_one_alert_and_moves_the_reference(self) -> None:
        new = a_plan("9650.00", TODAY)
        world = world_with_reference("10000.00", new, a_plan("10000.00", MONDAY))

        report = world.evaluate([world.outcome(new)])

        assert report.raised == (AlertAction(CHEAPER, SUBJECT),)
        [(alert_type, subject, title, payload)] = world.alerts.raised
        assert (alert_type, subject, title) == (CHEAPER, SUBJECT, "3 PCs: lista 3,5% mais barata")
        assert payload == {
            "list": SUBJECT,
            "name": LIST_NAME,
            "reference_total": "10000.00",
            "new_total": "9650.00",
            "percent": "3.5",
        }
        reference = world.references.get(LIST_ID)
        assert reference is not None
        assert (reference.total, reference.kind, reference.source_plan_id) == (
            money("9650.00"),
            ReferenceKind.ALERTED,
            new.plan_id,
        )

    def test_two_percent_raises_nothing_and_keeps_the_reference(self) -> None:
        new = a_plan("9800.00", TODAY)
        world = world_with_reference("10000.00", new)

        report = world.evaluate([world.outcome(new)])

        assert report.raised == ()
        assert world.alerts.raised == []
        reference = world.references.get(LIST_ID)
        assert reference is not None
        assert reference.total == money("10000.00")

    def test_exactly_three_percent_raises_and_one_cent_less_does_not(self) -> None:
        exact = a_plan("9700.00", TODAY)
        world = world_with_reference("10000.00", exact)
        assert world.evaluate([world.outcome(exact)]).raised == (AlertAction(CHEAPER, SUBJECT),)

        nearly = a_plan("9700.01", TODAY)
        other = world_with_reference("10000.00", nearly)
        assert other.evaluate([other.outcome(nearly)]).raised == ()

    def test_the_title_rounds_half_up_while_the_payload_keeps_one_decimal(self) -> None:
        new = a_plan("9655.00", TODAY)  # 3.45%
        world = world_with_reference("10000.00", new)

        world.evaluate([world.outcome(new)])

        assert world.alerts.raised[0][2] == "3 PCs: lista 3,5% mais barata"
        assert world.alerts.raised[0][3]["percent"] == "3.5"

    def test_the_same_total_in_the_next_run_does_not_alert_again(self) -> None:
        new = a_plan("9650.00", TODAY)
        world = world_with_reference("10000.00", new)
        world.evaluate([world.outcome(new)])

        again = a_plan("9650.00", sao_paulo(28, 12))
        world.plans.plans[LIST_ID] = (again, new)
        report = world.evaluate([world.outcome(again)])

        assert report.raised == ()
        assert len(world.alerts.raised) == 1

    def test_a_further_three_point_six_percent_drop_alerts_again_and_replaces_the_first(self) -> None:
        first = a_plan("9650.00", TODAY)
        world = world_with_reference("10000.00", first)
        world.evaluate([world.outcome(first)])

        second = a_plan("9300.00", sao_paulo(28, 12))  # 3.6% below 9650
        world.plans.plans[LIST_ID] = (second, first)
        report = world.evaluate([world.outcome(second)])

        assert report.cleared == (AlertAction(CHEAPER, SUBJECT),)
        assert report.raised == (AlertAction(CHEAPER, SUBJECT),)
        assert [raised[3]["reference_total"] for raised in world.alerts.raised] == ["10000.00", "9650.00"]
        assert world.alerts.open_subjects(CHEAPER) == (SUBJECT,)
        reference = world.references.get(LIST_ID)
        assert reference is not None
        assert reference.total == money("9300.00")

    def test_a_total_above_the_reference_never_raises_the_reference(self) -> None:
        new = a_plan("10500.00", TODAY)
        world = world_with_reference("10000.00", new)

        world.evaluate([world.outcome(new)])

        reference = world.references.get(LIST_ID)
        assert reference is not None
        assert reference.total == money("10000.00")
        assert world.alerts.raised == []

    def test_the_alert_of_a_renamed_list_still_belongs_to_the_list_id(self) -> None:
        new = a_plan("9000.00", TODAY)
        world = world_with_reference("10000.00", new)

        world.evaluate([world.outcome(new, name="Trio")])

        assert world.alerts.raised[0][1] == SUBJECT
        assert world.alerts.raised[0][2] == "Trio: lista 10,0% mais barata"

    def test_the_reference_moves_after_a_suppressed_answer_too(self) -> None:
        class AlwaysSuppressed(FakeAlertGateway):
            def raise_alert(
                self, alert_type: str, subject: str, title: str, payload: Mapping[str, PayloadValue]
            ) -> str:
                return "suppressed"

        new = a_plan("9000.00", TODAY)
        world = world_with_reference("10000.00", new)
        world.alerts = AlwaysSuppressed()

        report = world.evaluate([world.outcome(new)])

        assert report.suppressed == (AlertAction(CHEAPER, SUBJECT),)
        assert report.raised == ()
        reference = world.references.get(LIST_ID)
        assert reference is not None
        assert reference.total == money("9000.00")

    def test_the_reference_does_not_move_when_raising_fails_and_the_next_run_tries_again(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        new = a_plan("9000.00", TODAY)
        world = world_with_reference("10000.00", new)
        world.alerts.failing.add((CHEAPER, SUBJECT))

        with caplog.at_level(logging.ERROR):
            report = world.evaluate([world.outcome(new)])

        assert report.raised == ()
        assert report.skipped == (f"list {LIST_ID}: failed",)
        assert any("Could not evaluate the alerts of the list" in record.getMessage() for record in caplog.records)
        reference = world.references.get(LIST_ID)
        assert reference is not None
        assert reference.total == money("10000.00")
        world.alerts.failing.clear()
        assert world.evaluate([world.outcome(new)]).raised == (AlertAction(CHEAPER, SUBJECT),)


class TestFirstReference:
    def test_a_list_without_reference_gets_its_oldest_complete_plan_as_first_plan(self) -> None:
        oldest = a_plan("10000.00", MONDAY)
        new = a_plan("9650.00", TODAY)
        world = EvaluatorWorld()
        world.saved_list(new, a_plan("10500.00", TUESDAY, complete=False), oldest)

        report = world.evaluate([world.outcome(new)])

        assert report.raised == (AlertAction(CHEAPER, SUBJECT),)
        assert world.alerts.raised[0][3]["reference_total"] == "10000.00"
        reference = world.references.get(LIST_ID)
        assert reference is not None
        assert (reference.total, reference.kind, reference.source_plan_id) == (
            money("9650.00"),
            ReferenceKind.ALERTED,
            new.plan_id,
        )

    def test_when_the_new_plan_is_the_oldest_it_becomes_the_reference_and_nothing_is_compared(self) -> None:
        new = a_plan("9650.00", TODAY)
        world = EvaluatorWorld()
        world.saved_list(new)

        report = world.evaluate([world.outcome(new)])

        assert report.raised == ()
        reference = world.references.get(LIST_ID)
        assert reference is not None
        assert (reference.total, reference.kind, reference.source_plan_id) == (
            money("9650.00"),
            ReferenceKind.FIRST_PLAN,
            new.plan_id,
        )
        assert reference.set_at == world.clock.now()

    def test_an_incomplete_oldest_plan_is_not_the_reference(self) -> None:
        first_complete = a_plan("10000.00", TUESDAY)
        new = a_plan("9900.00", TODAY)
        world = EvaluatorWorld()
        world.saved_list(new, first_complete, a_plan("1.00", MONDAY, complete=False))

        world.evaluate([world.outcome(new)])

        assert world.references.get(LIST_ID) is not None
        assert world.alerts.raised == []  # 1% below the first complete plan

    def test_a_list_with_a_reference_does_not_get_a_new_first_plan(self) -> None:
        new = a_plan("9900.00", TODAY)
        world = world_with_reference("9000.00", new, a_plan("12000.00", MONDAY))

        world.evaluate([world.outcome(new)])

        reference = world.references.get(LIST_ID)
        assert reference is not None
        assert (reference.total, reference.kind) == (money("9000.00"), ReferenceKind.ALERTED)


class TestListsThatAreNotCompared:
    def test_an_incomplete_new_plan_is_skipped_and_the_reference_is_kept(self) -> None:
        new = a_plan("5000.00", TODAY, complete=False)
        world = world_with_reference("10000.00", new)

        report = world.evaluate([world.outcome(new)])

        assert report.raised == ()
        assert report.skipped == (f"list {LIST_ID}: incomplete plan",)
        reference = world.references.get(LIST_ID)
        assert reference is not None
        assert reference.total == money("10000.00")

    def test_an_incomplete_plan_does_not_create_a_reference(self) -> None:
        new = a_plan("5000.00", TODAY, complete=False)
        world = EvaluatorWorld()
        world.saved_list(new)

        world.evaluate([world.outcome(new)])

        assert world.references.get(LIST_ID) is None

    def test_a_plan_that_is_not_found_is_logged_and_skipped(self, caplog: pytest.LogCaptureFixture) -> None:
        world = world_with_reference("10000.00", a_plan("9000.00", TODAY))
        lost = a_plan("1.00", TODAY)

        with caplog.at_level(logging.WARNING):
            report = world.evaluate([world.outcome(lost)])

        assert report.skipped == (f"list {LIST_ID}: plan not found",)
        assert any("was not found" in record.getMessage() for record in caplog.records)
        assert world.alerts.raised == []

    def test_a_zero_reference_is_never_compared(self) -> None:
        new = a_plan("0.00", TODAY)
        world = world_with_reference("0.00", new)

        report = world.evaluate([world.outcome(new)])

        assert report.raised == ()
        assert world.alerts.raised == []

    def test_a_list_that_blows_up_does_not_stop_the_next_one(
        self, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        other_id = UUID(int=4)
        good = a_plan("9000.00", TODAY)
        world = EvaluatorWorld()
        world.saved_list(good, list_id=other_id)
        world.reference("10000.00", list_id=other_id)
        broken = a_plan("1.00", TODAY)
        original = world.plans.plans_of

        def plans_of(list_id: UUID) -> tuple[PlanRecord, ...]:
            if list_id == LIST_ID:
                raise RuntimeError("planning is down")
            return original(list_id)

        monkeypatch.setattr(world.plans, "plans_of", plans_of)

        with caplog.at_level(logging.ERROR):
            report = world.evaluate([world.outcome(broken), world.outcome(good, other_id, "Other")])

        assert report.raised == (AlertAction(CHEAPER, str(other_id)),)
        assert report.skipped == (f"list {LIST_ID}: failed",)

    def test_a_run_without_lists_and_without_items_does_nothing(self) -> None:
        report = EvaluatorWorld().evaluate()

        assert (report.raised, report.suppressed, report.cleared, report.skipped) == ((), (), (), ())


class TestCouponsLowerTheList:
    def arranged(
        self, new_total: str = "9200.00", verified_at: tuple[int, int] = (21, 15), applied: bool = True
    ) -> tuple[EvaluatorWorld, PlanRecord, PlanRecord]:
        previous = a_plan("10000.00", MONDAY)
        new = a_plan(new_total, TUESDAY)
        world = EvaluatorWorld()
        world.saved_list(new, previous)
        world.reference("1.00")  # nothing is cheaper than this: the list alert stays out of the way
        world.coupons.verified.append((sao_paulo(*verified_at), coupon("Kabum", "PROMO10")))
        if applied:
            world.coupons.applied[new.plan_id] = (coupon("Kabum", "PROMO10"),)
        return world, previous, new

    def test_a_coupon_verified_between_the_plans_and_applied_by_the_new_one_raises_the_alert(self) -> None:
        world, _, new = self.arranged()

        report = world.evaluate([world.outcome(new)])

        subject = f"{LIST_ID}|kabum|PROMO10"
        assert report.raised == (AlertAction(COUPON, subject),)
        [(alert_type, raised_subject, title, payload)] = world.alerts.raised
        assert (alert_type, raised_subject) == (COUPON, subject)
        assert title == 'Cupom PROMO10 (Kabum) baixou a lista "3 PCs"'
        assert payload == {
            "list": SUBJECT,
            "name": LIST_NAME,
            "coupon": "PROMO10",
            "source": "Kabum",
            "previous_total": "10000.00",
            "new_total": "9200.00",
        }

    def test_a_coupon_verified_before_the_previous_plan_is_not_new(self) -> None:
        world, _, new = self.arranged(verified_at=(21, 7))

        assert world.evaluate([world.outcome(new)]).raised == ()

    def test_a_coupon_verified_exactly_when_the_previous_plan_was_made_is_not_new(self) -> None:
        world, _, new = self.arranged(verified_at=(21, 8))

        assert world.evaluate([world.outcome(new)]).raised == ()

    def test_a_coupon_verified_exactly_when_the_new_plan_was_made_counts(self) -> None:
        world, _, new = self.arranged(verified_at=(22, 8))

        assert len(world.evaluate([world.outcome(new)]).raised) == 1

    def test_a_coupon_verified_after_the_new_plan_does_not_count_yet(self) -> None:
        world, _, new = self.arranged(verified_at=(22, 9))

        assert world.evaluate([world.outcome(new)]).raised == ()

    def test_a_verified_coupon_that_the_new_plan_does_not_apply_raises_nothing(self) -> None:
        world, _, new = self.arranged(applied=False)

        assert world.evaluate([world.outcome(new)]).raised == ()

    def test_an_applied_coupon_with_a_total_that_is_not_lower_raises_nothing(self) -> None:
        world, _, new = self.arranged(new_total="10000.00")

        assert world.evaluate([world.outcome(new)]).raised == ()

    def test_a_coupon_verified_twice_between_the_plans_raises_one_alert(self) -> None:
        world, _, new = self.arranged()
        world.coupons.verified.append((sao_paulo(21, 20), coupon("KABUM", "promo10")))

        report = world.evaluate([world.outcome(new)])

        assert len(report.raised) == 1
        assert world.alerts.open_subjects(COUPON) == (f"{LIST_ID}|kabum|PROMO10",)

    def test_the_next_run_with_the_same_coupon_is_suppressed_not_raised_again(self) -> None:
        world, _, new = self.arranged()
        world.evaluate([world.outcome(new)])

        third = a_plan("9100.00", sao_paulo(23, 8))
        world.plans.plans[LIST_ID] = (third, new, *world.plans.plans[LIST_ID][1:])
        world.coupons.applied[third.plan_id] = (coupon("Kabum", "PROMO10"),)
        world.coupons.verified.append((sao_paulo(22, 12), coupon("Kabum", "PROMO10")))
        report = world.evaluate([world.outcome(third)])

        assert report.raised == ()
        assert report.suppressed == (AlertAction(COUPON, f"{LIST_ID}|kabum|PROMO10"),)
        assert len([r for r in world.alerts.raised if r[0] == COUPON]) == 1

    def test_the_alert_is_cleared_when_the_latest_plan_stops_applying_the_coupon(self) -> None:
        world, _, new = self.arranged()
        world.evaluate([world.outcome(new)])
        third = a_plan("9300.00", sao_paulo(23, 8))
        world.plans.plans[LIST_ID] = (third, *world.plans.plans[LIST_ID])

        report = world.evaluate([world.outcome(third)])

        assert report.cleared == (AlertAction(COUPON, f"{LIST_ID}|kabum|PROMO10"),)
        assert world.alerts.open_subjects(COUPON) == ()

    def test_the_alert_stays_while_the_latest_plan_still_applies_the_coupon(self) -> None:
        world, _, new = self.arranged()
        world.evaluate([world.outcome(new)])
        third = a_plan("9300.00", sao_paulo(23, 8))
        world.plans.plans[LIST_ID] = (third, *world.plans.plans[LIST_ID])
        world.coupons.applied[third.plan_id] = (coupon("Kabum", "PROMO10"),)

        report = world.evaluate([world.outcome(third)])

        assert report.cleared == ()
        assert world.alerts.open_subjects(COUPON) == (f"{LIST_ID}|kabum|PROMO10",)

    def test_only_the_alerts_of_the_evaluated_list_are_cleared(self) -> None:
        world, _, new = self.arranged()
        foreign = f"{UUID(int=99)}|kabum|PROMO10"
        world.alerts.open[(COUPON, foreign)] = ("t", {})

        world.evaluate([world.outcome(new)])
        third = a_plan("9300.00", sao_paulo(23, 8))
        world.plans.plans[LIST_ID] = (third, *world.plans.plans[LIST_ID])
        world.evaluate([world.outcome(third)])

        assert world.alerts.open_subjects(COUPON) == (foreign,)

    def test_a_new_plan_without_a_previous_complete_plan_raises_nothing(self) -> None:
        new = a_plan("9200.00", TUESDAY)
        world = EvaluatorWorld()
        world.saved_list(new, a_plan("10000.00", MONDAY, complete=False))
        world.reference("1.00")
        world.coupons.verified.append((sao_paulo(21, 15), coupon("Kabum", "PROMO10")))
        world.coupons.applied[new.plan_id] = (coupon("Kabum", "PROMO10"),)

        assert world.evaluate([world.outcome(new)]).raised == ()

    def test_the_first_plan_of_a_list_has_no_previous_plan(self) -> None:
        new = a_plan("9200.00", TUESDAY)
        world = EvaluatorWorld()
        world.saved_list(new)
        world.coupons.verified.append((sao_paulo(21, 15), coupon("Kabum", "PROMO10")))
        world.coupons.applied[new.plan_id] = (coupon("Kabum", "PROMO10"),)

        assert world.evaluate([world.outcome(new)]).raised == ()

    def test_an_incomplete_plan_between_the_two_complete_ones_is_not_the_previous(self) -> None:
        previous = a_plan("10000.00", MONDAY)
        middle = a_plan("5000.00", sao_paulo(21, 20), complete=False)
        new = a_plan("9200.00", TUESDAY)
        world = EvaluatorWorld()
        world.saved_list(new, middle, previous)
        world.reference("1.00")
        world.coupons.verified.append((sao_paulo(21, 15), coupon("Kabum", "PROMO10")))
        world.coupons.applied[new.plan_id] = (coupon("Kabum", "PROMO10"),)

        report = world.evaluate([world.outcome(new)])

        assert world.alerts.raised[0][3]["previous_total"] == "10000.00"
        assert len(report.raised) == 1

    def test_two_coupons_give_two_alerts_in_a_stable_order(self) -> None:
        world, _, new = self.arranged()
        world.coupons.verified.append((sao_paulo(21, 16), coupon("Pichau", "FRETE")))
        world.coupons.applied[new.plan_id] = (coupon("Kabum", "PROMO10"), coupon("Pichau", "FRETE"))

        report = world.evaluate([world.outcome(new)])

        assert [action.subject for action in report.raised] == [
            f"{LIST_ID}|kabum|PROMO10",
            f"{LIST_ID}|pichau|FRETE",
        ]

    def test_the_coupon_alert_and_the_list_cheaper_alert_are_independent(self) -> None:
        world, _, new = self.arranged()
        world.reference("10000.00")

        report = world.evaluate([world.outcome(new)])

        assert sorted(action.alert_type for action in report.raised) == [COUPON, CHEAPER]


def test_a_second_list_is_evaluated_with_its_own_reference() -> None:
    other = UUID(int=8)
    a, b = a_plan("9000.00", TODAY), a_plan("9990.00", TODAY, plan_id=uuid7())
    world = EvaluatorWorld()
    world.saved_list(a)
    world.saved_list(b, list_id=other)
    world.reference("10000.00")
    world.reference("10000.00", list_id=other)

    report = world.evaluate([world.outcome(a), world.outcome(b, other, "Second")])

    assert report.raised == (AlertAction(CHEAPER, SUBJECT),)
