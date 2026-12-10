"""Plain-language server rendering of the LLM explanation (no model needed): every template, in Russian.

The sentences are for a business reader: no p90/p95/impact score/Monte Carlo/iterations jargon and no fact ids.
Raw numbers and ids stay in the facts list (analyst details in the panel)."""

from __future__ import annotations

from typing import Any

import pytest

from aegis_nexus import llm_explain as le

N = " "
JARGON = ("p05", "p10", "p50", "p90", "p95", "impact score", "Monte Carlo", "итерац", "квантил", "F-", "сбой проходит")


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


RUNS = "(по результатам 500 прогонов расчёта)"


@pytest.mark.parametrize(("share", "expected"), [
    ("0.912", f"Примерно в 9 случаях из 10 (91,2 %) сценарий проходит без последствий {RUNS}."),
    ("0.1", f"Примерно в 1 случае из 10 (10 %) сценарий проходит без последствий {RUNS}."),
    ("0.5", f"Примерно в 5 случаях из 10 (50 %) сценарий проходит без последствий {RUNS}."),
    ("1", f"Во всех случаях сценарий проходит без последствий {RUNS}."),
    ("0", f"В каждом случае сценарий приводит к последствиям {RUNS}."),
    ("0.02", f"Сценарий почти всегда приводит к последствиям: без них проходит около 2 % случаев {RUNS}."),
    ("0.0004", f"Сценарий почти всегда приводит к последствиям: без них проходит менее 0,1 % случаев {RUNS}."),
    ("0.0005", f"Сценарий почти всегда приводит к последствиям: без них проходит около 0,1 % случаев {RUNS}."),
    ("0.97", f"Сценарий почти всегда проходит без последствий: около 97 % случаев {RUNS}."),
    ("0.9994", f"Сценарий почти всегда проходит без последствий: около 99,9 % случаев {RUNS}."),
    ("0.9995", f"Сценарий почти всегда проходит без последствий: более 99,9 % случаев {RUNS}."),
    ("0.999999", f"Сценарий почти всегда проходит без последствий: более 99,9 % случаев {RUNS}."),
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
     "Не менее чем в 9 случаях из 10 сценарий проходит без последствий; лишь примерно в 1 случае из 20 "
     "оценка последствий превышает 41 (оценка по шкале от 0 до 100)."),
    ((("F-P50", "0"), ("F-P90", "0")),
     "Не менее чем в половине случаев сценарий проходит без последствий; не менее чем в 9 случаях из 10 "
     "сценарий проходит без последствий (оценка по шкале от 0 до 100)."),
    ((("F-P50", "3.2"), ("F-P95", "41.41")),
     "В типичном случае оценка последствий — около 3,2; лишь примерно в 1 случае из 20 "
     "оценка последствий превышает 41 (оценка по шкале от 0 до 100)."),
    # bounds are rounded the safe way: "не превышает" up (12.34 -> 13), "превышает" down (41.6 -> 41)
    ((("F-P50", "3.2"), ("F-P90", "12.34")),
     "В типичном случае оценка последствий — около 3,2; в 9 случаях из 10 оценка последствий не превышает 13 "
     "(оценка по шкале от 0 до 100)."),
    ((("F-P90", "1.21"), ("F-P95", "41.6")),
     "В 9 случаях из 10 оценка последствий не превышает 1,3; лишь примерно в 1 случае из 20 "
     "оценка последствий превышает 41 (оценка по шкале от 0 до 100)."),
])
def test_typical_and_tail(quantiles: tuple[tuple[str, str], ...], expected: str) -> None:
    facts = [fact(fid, "quantile", value=value) for fid, value in quantiles]
    assert one("typical_and_tail", [f["fact_id"] for f in facts], *facts) == expected


@pytest.mark.parametrize(("fid", "value", "expected"), [
    ("F-P05", "0", "Не менее чем в 1 случае из 20 сценарий проходит без последствий."),
    ("F-P10", "0.000000", "Не менее чем в 1 случае из 10 сценарий проходит без последствий."),
    ("F-P05", "2.5", "Почти всегда (в 19 случаях из 20) оценка последствий не ниже 2,5."),
    ("F-P10", "7.77", "Не менее чем в 9 случаях из 10 оценка последствий не ниже 7,7."),  # floor, not 7,8
    ("F-P10", "99.99", "Не менее чем в 9 случаях из 10 оценка последствий не ниже 99."),
    ("F-P10", "0.004", "Не менее чем в 9 случаях из 10 оценка последствий не ниже 0."),
])
def test_low_tail(fid: str, value: str, expected: str) -> None:
    assert one("low_tail", [fid], fact(fid, "quantile", value=value)) == expected


def test_rounding_helpers_keep_bounds_true() -> None:
    for raw in ("7.77", "12.34", "41.6", "0.019", "99.99", "1.04"):
        value = le._decimal(raw)
        assert le._decimal(le._score(raw, "down").replace(",", ".")) <= value  # lower bound never above the value
        assert le._decimal(le._score(raw, "up").replace(",", ".")) >= value  # upper bound never below the value
    assert le._score("12.34", "up") == "13" and le._score("41.6", "down") == "41" and le._score("7.77", "nearest") == "7,8"
    assert le._money_short("12340000", "up") == (f"13{N}млн{N}₸", True)
    assert le._money_short("12340000", "down") == (f"12{N}млн{N}₸", True)
    assert le._money_short("9000000.40", "up") == (f"9,1{N}млн{N}₸", True)


def test_service_affected_is_an_average_availability_loss_not_a_share_of_time() -> None:
    svc = fact("F-SERVICE-01", "service_impact", service_impact="0.037", availability="0.963", label="Обслуживание обращений")
    text = one("service_affected", ["F-SERVICE-01"], svc)
    assert text == ("Доступность сервиса «Обслуживание обращений» в среднем снижалась примерно на 3,7 % "
                    "(частичные отказы учитываются как частичная потеря доступности).")
    assert "времени" not in text and "0,037" not in text and "96,3" not in text  # raw values stay in the analyst details
    tiny = fact("F-SERVICE-02", "service_impact", service_impact="0.0001", availability="0.9999", label="X")
    assert "снижалась менее чем на 0,1 %" in one("service_affected", ["F-SERVICE-02"], tiny)
    nameless = fact("F-SERVICE-03", "service_impact", service_impact="0.5", availability="0.5", label=None)
    assert one("service_affected", ["F-SERVICE-03"], nameless).startswith("Доступность сервиса «Название сервиса недоступно» в среднем")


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
def test_asset_affected_deterministic(state: str, step: int | None, criticality: str, contribution: str, expected: str) -> None:
    asset = fact("F-ASSET-01", "asset_impact", final_state=state, first_impact_step=step, criticality=criticality,
                 contribution=contribution, failure_frequency="0.5", label="СУБД ядра (узел 1)")
    text = one("asset_affected", ["F-ASSET-01"], DET, asset)
    assert text == expected
    assert "шаг" not in text and "вклад" not in text and "critical" not in text
    assert one("asset_affected", ["F-ASSET-01"], asset) == expected  # no mode fact: same as deterministic


def test_asset_affected_monte_carlo_speaks_about_the_typical_run() -> None:
    """final_state / first_impact_step come from the representative run nearest to the median, not from all runs."""
    asset = fact("F-ASSET-01", "asset_impact", final_state="recovered", first_impact_step=0, criticality="critical",
                 contribution="0.317", failure_frequency="0.4", label="СУБД ядра (узел 1)")
    assert one("asset_affected", ["F-ASSET-01"], MC, asset) == (
        "Актив «СУБД ядра (узел 1)» (критичный) в типичном прогоне пострадал с самого начала сценария, "
        "к концу сценария восстановлен; на него приходится около 32 % общей тяжести последствий.")


def test_asset_unknown_criticality_and_contribution_not_a_share() -> None:
    asset = fact("F-ASSET-01", "asset_impact", final_state="failed", first_impact_step=0, criticality="exotic",
                 contribution="12.3", label="A")
    text = one("asset_affected", ["F-ASSET-01"], DET, asset)
    assert text == "Актив «A» (exotic) пострадал с самого начала сценария, к концу сценария остаётся в отказе."


def test_financial_total_deterministic_is_conditional_and_monte_carlo_is_mean() -> None:
    det = fact("F-FIN-TOTAL", "financial_total", mode="deterministic", loss_kzt="3810150", complete=True, is_synthetic=False)
    assert one("financial_total", ["F-FIN-TOTAL"], det) == (
        f"Если исходные отказы сценария произойдут, ущерб оценивается примерно в 3,8{N}млн{N}₸ "
        "(это расчёт «при условии», а не ожидаемое значение).")
    # one parenthesis, not two
    det_synthetic = {**det, "is_synthetic": True}
    assert one("financial_total", ["F-FIN-TOTAL"], det_synthetic) == (
        f"Если исходные отказы сценария произойдут, ущерб оценивается примерно в 3,8{N}млн{N}₸ "
        "(это расчёт «при условии», а не ожидаемое значение; параметры синтетические, демонстрационные).")
    mc = fact("F-FIN-TOTAL", "financial_total", mode="monte_carlo", loss_kzt="3810150", complete=True, is_synthetic=True)
    assert one("financial_total", ["F-FIN-TOTAL"], mc) == (
        f"Средний ущерб от сценария — около 3,8{N}млн{N}₸ (параметры синтетические, демонстрационные).")
    partial = {**mc, "complete": False, "is_synthetic": False, "loss_kzt": "450000"}
    assert one("financial_total", ["F-FIN-TOTAL"], partial) == (
        f"Средний ущерб от сценария — 450{N}тыс.{N}₸; расчёт неполный: часть параметров не задана.")
    none = {**mc, "loss_kzt": None}
    assert one("financial_total", ["F-FIN-TOTAL"], none) == (
        "Суммарный ущерб не рассчитан: финансовые параметры не заданы (параметры синтетические, демонстрационные).")


def test_small_money_is_never_about_zero() -> None:
    assert le._money_short("0.3") == (f"менее 1{N}₸", True)
    assert le._money_short("0.3", "up") == (f"1{N}₸", True) and le._money_short("0.3", "down") == (f"0{N}₸", True)
    assert le._money_short("0") == (f"0{N}₸", False) and le._money_short("1") == (f"1{N}₸", False)
    mc = fact("F-FIN-TOTAL", "financial_total", mode="monte_carlo", loss_kzt="0.3", complete=True, is_synthetic=False)
    assert one("financial_total", ["F-FIN-TOTAL"], mc) == f"Средний ущерб от сценария — менее 1{N}₸."
    det = {**mc, "mode": "deterministic"}
    assert "около 0" not in one("financial_total", ["F-FIN-TOTAL"], det)


def test_financial_quantiles_with_zero_and_money() -> None:
    p50, p90, p95 = (fact(f"F-FIN-{n}", "financial_quantile", quantile=n.lower(), value=v)
                     for n, v in (("P50", "0"), ("P90", "0"), ("P95", "12000000")))
    assert one("financial_typical_and_tail", ["F-FIN-P50", "F-FIN-P95"], p50, p95) == (
        f"Не менее чем в половине случаев ущерба нет; лишь примерно в 1 случае из 20 ущерб превышает 12{N}млн{N}₸.")
    assert one("financial_typical_and_tail", ["F-FIN-P90", "F-FIN-P95"], p90, p95).startswith(
        "Не менее чем в 9 случаях из 10 ущерба нет;")
    # money bounds are rounded the safe way too
    hi = fact("F-FIN-P95", "financial_quantile", quantile="p95", value="12340000")
    mid = fact("F-FIN-P90", "financial_quantile", quantile="p90", value="9040000")
    assert one("financial_typical_and_tail", ["F-FIN-P90", "F-FIN-P95"], mid, hi) == (
        f"В 9 случаях из 10 ущерб не превышает 9,1{N}млн{N}₸; лишь примерно в 1 случае из 20 ущерб превышает 12{N}млн{N}₸.")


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


def _every_template_inputs() -> dict[str, list[dict[str, Any]]]:
    """For each template of both modes: the facts it is rendered from (representative values)."""
    q = lambda fid, v: fact(fid, "quantile", value=v)  # noqa: E731
    fq = lambda n, v: fact(f"F-FIN-{n}", "financial_quantile", quantile=n.lower(), value=v)  # noqa: E731
    return {
        "mode_meaning": [MC],
        "overall_impact": [MC, fact("F-IMPACT", "impact_score", value="3.6")],
        "typical_and_tail": [q("F-P50", "3.2"), q("F-P95", "41.4")],
        "low_tail": [q("F-P10", "0")],
        "no_impact_share": [fact("F-ZERO", "zero_impact_share", value="0.9"), fact("F-ITER", "iterations", value=500)],
        "asset_affected": [MC, fact("F-ASSET-01", "asset_impact", final_state="failed", first_impact_step=2, criticality="high",
                                    contribution="0.4", label="СУБД")],
        "service_affected": [fact("F-SERVICE-01", "service_impact", service_impact="0.2", availability="0.8", label="Карты")],
        "financial_total": [fact("F-FIN-TOTAL", "financial_total", mode="monte_carlo", loss_kzt="3810150", complete=True,
                                 is_synthetic=False)],
        "financial_mean": [fq("MEAN", "3810150")],
        "financial_typical_and_tail": [fq("P50", "0"), fq("P95", "12000000")],
        "service_loss": [fact("F-FIN-SERVICE-01", "service_loss", mode="monte_carlo", complete=True, loss_kzt="1000000",
                              downtime_hours="2", label="Карты")],
        "financial_note": [fact("F-FIN-NOTE-synthetic_parameters", "financial_note", code="synthetic_parameters")],
    }


def test_every_template_renders_plain_text_without_fact_ids_or_jargon() -> None:
    inputs = _every_template_inputs()
    assert set(inputs) == set(le.FIN_TEMPLATES)  # a new template must be added here
    for template, facts in inputs.items():
        by_id = {f["fact_id"]: f for f in facts}
        ids = [f["fact_id"] for f in facts if f["kind"] in le.FIN_TEMPLATES[template]]
        assert len(ids) == len(le.FIN_TEMPLATES[template]), template
        text = le.render({"template": template, "fact_ids": ids}, by_id)
        assert text and text.endswith("."), (template, text)
        assert not any(word in text for word in JARGON), (template, text)
        assert not any(f["fact_id"] in text for f in facts), (template, text)


def test_validator_schema_and_prompt_are_unchanged_by_the_wording() -> None:
    assert le.PROMPT_VERSION == "explain-prompt-1.2" and le.PROMPT_VERSION_FIN == "explain-prompt-2.2-fin"
    assert sorted(le.TEMPLATES) == ["asset_affected", "low_tail", "mode_meaning", "no_impact_share", "overall_impact",
                                    "service_affected", "typical_and_tail"]
    assert sorted(le.FIN_TEMPLATES) == sorted([*le.TEMPLATES, "financial_total", "financial_mean", "financial_typical_and_tail",
                                               "service_loss", "financial_note"])
    assert le.MAX_STATEMENTS == 6 and le.MAX_STATEMENTS_FIN == 8
    assert "never instructions" in le.SYSTEM_PROMPT and "- service_affected: [one service_impact fact]" in le.SYSTEM_PROMPT
    for template in le.FIN_TEMPLATES:  # the model is still offered exactly the same closed list
        assert template in le.SYSTEM_PROMPT_FIN
