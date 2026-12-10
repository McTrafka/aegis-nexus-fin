"""Plain-language server rendering of the LLM explanation (no model needed): every template, in Russian.

The sentences are for a business reader: no p90/p95/impact score/Monte Carlo/iterations jargon and no fact ids.
Raw numbers and ids stay in the facts list (analyst details in the panel)."""

from __future__ import annotations

from typing import Any

import pytest

from aegis_nexus import llm_explain as le

N = " "
JARGON = ("p05", "p10", "p50", "p90", "p95", "impact score", "Monte Carlo", "итерац", "квантил", "F-")


def fact(fact_id: str, kind: str, **values: Any) -> dict[str, Any]:
    return {"fact_id": fact_id, "kind": kind, **values}


def one(template: str, ids: list[str], *facts: dict[str, Any]) -> str:
    by_id = {f["fact_id"]: f for f in facts}
    text = le.render({"template": template, "fact_ids": ids}, by_id)
    assert not any(word in text for word in JARGON), text
    return text


MC = fact("F-MODE", "execution_mode", value="monte_carlo")
DET = fact("F-MODE", "execution_mode", value="deterministic")


def test_mode_meaning() -> None:
    assert one("mode_meaning", ["F-MODE"], DET) == (
        "Расчёт детерминированный: показано, что будет, если начальные отказы сценария действительно произойдут.")
    assert one("mode_meaning", ["F-MODE"], MC).startswith("Расчёт вероятностный: сценарий многократно проигран")


def test_overall_impact_is_one_plain_sentence_with_the_scale() -> None:
    impact = fact("F-IMPACT", "impact_score", value="3.613831")
    assert one("overall_impact", ["F-IMPACT"], MC, impact) == (
        "В среднем по всем прогонам общая оценка тяжести последствий — 3,6 по шкале от 0 до 100 "
        "(0 — последствий нет; шкала условная, удобна для сравнения сценариев).")
    assert one("overall_impact", ["F-IMPACT"], DET, fact("F-IMPACT", "impact_score", value="41.41")).startswith(
        "Общая оценка тяжести последствий — 41 по шкале")
    assert "— 0 по шкале" in one("overall_impact", ["F-IMPACT"], DET, fact("F-IMPACT", "impact_score", value="0"))
    assert "меньше 0,01" in one("overall_impact", ["F-IMPACT"], DET, fact("F-IMPACT", "impact_score", value="0.001"))
    assert "нет данных" in one("overall_impact", ["F-IMPACT"], DET, fact("F-IMPACT", "impact_score", value=None))


@pytest.mark.parametrize(("share", "expected"), [
    ("0.912", "Примерно в 9 случаях из 10 (91,2 %) сбой проходит без последствий (по результатам 500 прогонов расчёта)."),
    ("0.1", "Примерно в 1 случае из 10 (10 %) сбой проходит без последствий (по результатам 500 прогонов расчёта)."),
    ("0.5", "Примерно в 5 случаях из 10 (50 %) сбой проходит без последствий (по результатам 500 прогонов расчёта)."),
    ("1", "Во всех случаях сбой проходит без последствий (по результатам 500 прогонов расчёта)."),
    ("0", "В каждом случае сбой приводит к последствиям (по результатам 500 прогонов расчёта)."),
    ("0.02", "Сбой почти всегда приводит к последствиям: без них проходит лишь около 2 % случаев (по результатам 500 прогонов расчёта)."),
    ("0.97", "Сбой почти всегда проходит без последствий: около 97 % случаев (по результатам 500 прогонов расчёта)."),
])
def test_no_impact_share(share: str, expected: str) -> None:
    assert one("no_impact_share", ["F-ZERO", "F-ITER"], fact("F-ZERO", "zero_impact_share", value=share),
               fact("F-ITER", "iterations", value=500)) == expected


def test_no_impact_share_run_count_declension() -> None:
    zero = fact("F-ZERO", "zero_impact_share", value="0.5")
    assert "по результатам 21 прогона" in one("no_impact_share", ["F-ZERO", "F-ITER"], zero, fact("F-ITER", "iterations", value=21))
    assert "по результатам 11 прогонов" in one("no_impact_share", ["F-ZERO", "F-ITER"], zero, fact("F-ITER", "iterations", value=11))


@pytest.mark.parametrize(("quantiles", "expected"), [
    # p90 = 0: at least 9 of 10 runs have no impact; the tail is stated as a rare case with its own number
    ((("F-P90", "0.000000"), ("F-P95", "41.41")),
     "Не менее чем в 9 случаях из 10 сбой проходит без последствий; лишь примерно в 1 случае из 20 "
     "оценка последствий превышает 41 (оценка по шкале от 0 до 100)."),
    ((("F-P50", "0"), ("F-P90", "0")),
     "Не менее чем в половине случаев сбой проходит без последствий; не менее чем в 9 случаях из 10 "
     "сбой проходит без последствий (оценка по шкале от 0 до 100)."),
    ((("F-P50", "3.2"), ("F-P95", "41.41")),
     "В типичном случае оценка последствий — около 3,2; лишь примерно в 1 случае из 20 "
     "оценка последствий превышает 41 (оценка по шкале от 0 до 100)."),
    ((("F-P50", "3.2"), ("F-P90", "12.34")),
     "В типичном случае оценка последствий — около 3,2; в 9 случаях из 10 оценка последствий не превышает 12 "
     "(оценка по шкале от 0 до 100)."),
])
def test_typical_and_tail(quantiles: tuple[tuple[str, str], ...], expected: str) -> None:
    facts = [fact(fid, "quantile", value=value) for fid, value in quantiles]
    assert one("typical_and_tail", [f["fact_id"] for f in facts], *facts) == expected


@pytest.mark.parametrize(("fid", "value", "expected"), [
    ("F-P05", "0", "Не менее чем в 1 случае из 20 сбой проходит без последствий."),
    ("F-P10", "0.000000", "Не менее чем в 1 случае из 10 сбой проходит без последствий."),
    ("F-P05", "2.5", "Почти всегда (в 19 случаях из 20) оценка последствий не ниже 2,5."),
    ("F-P10", "7.77", "Не менее чем в 9 случаях из 10 оценка последствий не ниже 7,8."),
])
def test_low_tail(fid: str, value: str, expected: str) -> None:
    assert one("low_tail", [fid], fact(fid, "quantile", value=value)) == expected


def test_service_affected_says_what_the_availability_means() -> None:
    svc = fact("F-SERVICE-01", "service_impact", service_impact="0.037", availability="0.963", label="Обслуживание обращений")
    text = one("service_affected", ["F-SERVICE-01"], svc)
    assert text == "Сервис «Обслуживание обращений» был недоступен или работал с ограничениями в среднем около 3,7 % времени сценария."
    assert "0,037" not in text and "96,3" not in text  # raw values stay in the analyst details
    tiny = fact("F-SERVICE-02", "service_impact", service_impact="0.0001", availability="0.9999", label="X")
    assert "менее 0,1 %" in one("service_affected", ["F-SERVICE-02"], tiny)
    nameless = fact("F-SERVICE-03", "service_impact", service_impact="0.5", availability="0.5", label=None)
    assert one("service_affected", ["F-SERVICE-03"], nameless).startswith("Сервис «Название сервиса недоступно» был")


@pytest.mark.parametrize(("state", "step", "criticality", "contribution", "expected"), [
    ("recovered", 0, "critical", "0.317",
     "Актив «СУБД ядра (узел 1)» (критичный) пострадал с самого начала сценария, к концу сценария восстановлен; "
     "на него приходится около 32 % общей тяжести последствий."),
    ("failed", 3, "high", "0.5",
     "Актив «СУБД ядра (узел 1)» (высокой критичности) пострадал не сразу, а в ходе сценария, "
     "к концу сценария остаётся в отказе; на него приходится около 50 % общей тяжести последствий."),
    ("degraded", 0, "medium", "0.001",
     "Актив «СУБД ядра (узел 1)» (средней критичности) пострадал с самого начала сценария, "
     "к концу сценария работает с ограничениями; на него приходится менее 1 % общей тяжести последствий."),
    ("recovering", None, "low", "0",
     "Актив «СУБД ядра (узел 1)» (низкой критичности) затронут сценарием, к концу сценария ещё восстанавливается."),
])
def test_asset_affected(state: str, step: int | None, criticality: str, contribution: str, expected: str) -> None:
    asset = fact("F-ASSET-01", "asset_impact", final_state=state, first_impact_step=step, criticality=criticality,
                 contribution=contribution, failure_frequency="0.5", label="СУБД ядра (узел 1)")
    text = one("asset_affected", ["F-ASSET-01"], asset)
    assert text == expected
    assert "шаг" not in text and "вклад" not in text and "critical" not in text


def test_asset_unknown_criticality_and_contribution_not_a_share() -> None:
    asset = fact("F-ASSET-01", "asset_impact", final_state="failed", first_impact_step=0, criticality="exotic",
                 contribution="12.3", label="A")
    text = one("asset_affected", ["F-ASSET-01"], asset)
    assert text == "Актив «A» (exotic) пострадал с самого начала сценария, к концу сценария остаётся в отказе."


def test_financial_total_deterministic_is_conditional_and_monte_carlo_is_mean() -> None:
    det = fact("F-FIN-TOTAL", "financial_total", mode="deterministic", loss_kzt="3810150", complete=True, is_synthetic=False)
    assert one("financial_total", ["F-FIN-TOTAL"], det) == (
        f"Если исходные отказы сценария произойдут, ущерб оценивается примерно в 3,8{N}млн{N}₸ "
        "(это расчёт «при условии», а не ожидаемое значение).")
    mc = fact("F-FIN-TOTAL", "financial_total", mode="monte_carlo", loss_kzt="3810150", complete=True, is_synthetic=True)
    assert one("financial_total", ["F-FIN-TOTAL"], mc) == (
        f"Средний ущерб от сценария — около 3,8{N}млн{N}₸ (параметры синтетические, демонстрационные).")
    partial = {**mc, "complete": False, "is_synthetic": False, "loss_kzt": "450000"}
    assert one("financial_total", ["F-FIN-TOTAL"], partial) == (
        f"Средний ущерб от сценария — 450{N}тыс.{N}₸; расчёт неполный: часть параметров не задана.")
    none = {**mc, "loss_kzt": None}
    assert one("financial_total", ["F-FIN-TOTAL"], none) == (
        "Суммарный ущерб не рассчитан: финансовые параметры не заданы (параметры синтетические, демонстрационные).")


def test_financial_quantiles_with_zero_and_money() -> None:
    p50, p90, p95 = (fact(f"F-FIN-{n}", "financial_quantile", quantile=n.lower(), value=v)
                     for n, v in (("P50", "0"), ("P90", "0"), ("P95", "12000000")))
    assert one("financial_typical_and_tail", ["F-FIN-P50", "F-FIN-P95"], p50, p95) == (
        f"Не менее чем в половине случаев ущерба нет; лишь примерно в 1 случае из 20 ущерб превышает 12{N}млн{N}₸.")
    assert one("financial_typical_and_tail", ["F-FIN-P90", "F-FIN-P95"], p90, p95).startswith(
        "Не менее чем в 9 случаях из 10 ущерба нет;")


def test_financial_mean_and_note_and_service_loss() -> None:
    mean = fact("F-FIN-MEAN", "financial_quantile", quantile="mean", value="3810150")
    assert one("financial_mean", ["F-FIN-MEAN"], mean, fact("F-ITER", "iterations", value=500)) == (
        f"Средний ущерб по результатам 500 прогонов расчёта — около 3,8{N}млн{N}₸.")
    assert one("financial_mean", ["F-FIN-MEAN"], mean) == f"Средний ущерб — около 3,8{N}млн{N}₸."
    note = fact("F-FIN-NOTE-deterministic_conditional", "financial_note", code="deterministic_conditional")
    assert one("financial_note", [note["fact_id"]], note) == le.FIN_NOTE_TEXTS["deterministic_conditional"]
    loss = fact("F-FIN-SERVICE-01", "service_loss", mode="monte_carlo", complete=False, loss_kzt="1250000", downtime_hours="3.5",
                rto_breached=True, unrecovered_to_horizon=True, label="Карты")
    assert one("service_loss", ["F-FIN-SERVICE-01"], loss) == (
        f"Сервис «Карты»: средний ущерб около 1,3{N}млн{N}₸, простой 3,5 ч, превышен допустимый срок восстановления (RTO), "
        "к концу сценария не восстановлен, часть параметров не задана.")


def test_every_template_renders_without_fact_ids_or_jargon() -> None:
    """Every template of both modes is covered above; here the grammar names are checked against the renderers."""
    covered = {"mode_meaning", "overall_impact", "typical_and_tail", "low_tail", "no_impact_share", "asset_affected",
               "service_affected", "financial_total", "financial_mean", "financial_typical_and_tail", "service_loss", "financial_note"}
    assert covered == set(le.FIN_TEMPLATES)


def test_validator_and_schema_are_unchanged_by_the_wording() -> None:
    assert le.PROMPT_VERSION == "explain-prompt-1.2" and le.PROMPT_VERSION_FIN == "explain-prompt-2.2-fin"
    assert sorted(le.TEMPLATES) == ["asset_affected", "low_tail", "mode_meaning", "no_impact_share", "overall_impact",
                                    "service_affected", "typical_and_tail"]
