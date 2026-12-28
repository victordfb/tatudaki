from datetime import datetime

from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.desktop.sources_model import SourceRowModel, build_source_rows, prices_read
from tests.desktop_review_world import CHECKED, a_blocked_source, a_source


def one(**overrides: object) -> SourceRowModel:
    return build_source_rows((a_source(**overrides),))[0]  # type: ignore[arg-type]


def test_rows_follow_the_registration_order() -> None:
    rows = build_source_rows((a_source("kabum", "Kabum"), a_source("pichau", "Pichau")))

    assert [(row.source_id, row.name) for row in rows] == [("kabum", "Kabum"), ("pichau", "Pichau")]


def test_a_blocked_source_shows_the_reason_the_check_time_and_stale_offers() -> None:
    row = build_source_rows((a_blocked_source(),))[0]

    assert row.health_text == "Bloqueado"
    assert row.is_blocked is True
    assert row.reason_text == "precisa de verificação humana"
    assert row.last_run_text is not None
    assert "28/12/2026 12:00" in row.last_run_text
    assert row.stale_text == "ofertas antigas fora dos planos"


def test_stale_offers_are_shown_only_when_they_are_stale() -> None:
    assert one(health="healthy", stale=False).stale_text is None
    assert one(health="blocked", reason="human_check", stale=False).stale_text is None


def test_a_source_never_read_says_so_and_has_no_last_run() -> None:
    row = one(health=None, reason=None, since=None, checked_at=None, results=None)

    assert row.health_text == "Ainda não lida"
    assert row.last_run_text is None
    assert row.since_text is None
    assert row.reason_text is None


def test_a_failing_source_shows_the_stored_detail_under_last_error() -> None:
    row = one(health="failing", reason="run_failed", detail="TimeoutError while searching")

    assert row.health_text == "Falhando"
    assert row.reason_text == "a leitura falhou"
    assert row.last_error_text == "Último erro: TimeoutError while searching"


def test_a_healthy_source_with_a_detail_shows_it_too() -> None:
    row = one(health="healthy", detail="the last run failed but data is trusted")

    assert row.health_text == "Saudável"
    assert row.last_error_text == "Último erro: the last run failed but data is trusted"


def test_no_detail_means_no_last_error() -> None:
    assert one(detail=None).last_error_text is None
    assert one(detail="").last_error_text is None


def test_the_reasons_are_in_pt_br() -> None:
    assert one(health="failing", reason="no_results").reason_text == "a busca não trouxe resultados"
    assert one(health="failing", reason="run_failed").reason_text == "a leitura falhou"


def test_the_last_run_shows_its_time_and_number_of_results() -> None:
    row = one(results=42)

    assert row.last_run_text == "Última leitura: 28/12/2026 12:00 (42 preços lidos)"


def test_one_result_is_singular_and_a_missing_count_is_said() -> None:
    assert prices_read(1) == "1 preço lido"
    assert prices_read(0) == "0 preços lidos"
    assert one(results=None).last_run_text == "Última leitura: 28/12/2026 12:00 (sem contagem)"


def test_since_and_last_healthy_times_are_shown_for_an_unhealthy_source() -> None:
    healthy_at = datetime(2026, 12, 27, 8, 5, tzinfo=BUSINESS_TIME_ZONE)
    row = one(health="blocked", reason="human_check", since=CHECKED, last_healthy_at=healthy_at)

    assert row.since_text == "desde 28/12/2026 12:00"
    assert row.last_healthy_text == "Última leitura saudável: 27/12/2026 08:05"


def test_a_healthy_source_does_not_repeat_the_last_healthy_time() -> None:
    row = one(health="healthy", last_healthy_at=CHECKED)

    assert row.last_healthy_text is None
