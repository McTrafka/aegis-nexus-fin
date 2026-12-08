# FIN-1.0 — финансовый модуль (перевод результатов моделирования в ₸)

Статус: утверждено для BUILD / SHOW 2026. Контракт API: 0.23.0-working (аддитивно к 0.22.0).
Миграция: `0018_financial_parameters.sql`. Метод версионирован: `method_version = "FIN-1.0"`;
любое изменение формул ниже — новая версия метода, а не правка этой.

Все суммы — в тенге (`currency = "KZT"`), только синтетические/демонстрационные данные.

## 1. Входные параметры

| Где | Поле | Смысл |
|---|---|---|
| `business_service_financials` | `revenue_loss_per_hour_kzt` | потеря выручки за час простоя сервиса |
| | `data_loss_cost_per_hour_kzt` | стоимость часа потерянных данных — **хранится, но в FIN-1.0 не используется** (§2.5) |
| | `incident_fixed_cost_kzt` | фиксированная стоимость инцидента (реагирование, разбор), если сервис затронут |
| | `rto_breach_penalty_kzt` | штраф за нарушение RTO (один раз за событие) |
| `control_set_financials` | `implementation_cost_kzt` | разовая стоимость внедрения набора мер |
| | `annual_maintenance_kzt` | стоимость обслуживания мер за год |
| `risk_assessment` | `annual_frequency`, `residual_annual_frequency` | частота события в год (0…1000), до и после мер |

`NULL` = «не задано»; сервер никогда не подменяет его нулём в ответах. В расчёте незаданная
составляющая не учитывается и перечисляется в `missing_parameters` (§2.4).

Править параметры можно при любом статусе модели, кроме `archived` (опубликованная — можно):
параметры — надстройка над моделью и не входят в её контрольную сумму. Прошлые результаты не
меняются, потому что параметры копируются в результат (`params_snapshot`, §3).

## 2. Ущерб по сервису за одно событие (одна детерминированная прогонка или одна итерация Монте-Карло)

Источник — `service_results` движка (`simulation_engine.py` v0.11.0):

* сервис **затронут**, если `first_impact_step` не `null`;
* `simulated_recovery_minutes` — длительность простоя от первого нарушения до восстановления
  (`(first_recovery_step − first_impact_step) × step_duration_minutes`).

### 2.1 Длительность простоя

```
если сервис не затронут:             downtime_minutes = 0
если восстановлен:                   downtime_minutes = simulated_recovery_minutes
если не восстановлен к концу сценария (first_impact_step задан, simulated_recovery_minutes = null):
    downtime_minutes = (max_steps + 1 − first_impact_step) × step_duration_minutes
    флаг unrecovered_to_horizon = true   (ущерб — нижняя оценка)
downtime_hours = downtime_minutes / 60
```

Формула «до горизонта» совпадает с формулой движка для восстановленного сервиса, если считать
шагом восстановления первый шаг за горизонтом (`max_steps + 1`). Движок отдаёт
`simulated_recovery_minutes` целым числом (усечение `int`); ветка «до горизонта» не усекается.
При целом `step_duration_minutes` (все сценарии проекта) ветки совпадают.

Допущение: простой — от первого нарушения до последнего нарушенного шага включительно (как в
движке); при перемежающихся сбоях промежутки доступности внутри этого окна тоже считаются
простоем, ущерб может быть завышен.

### 2.2 Нарушение RTO

`rto_breached = downtime_minutes > rto_target_minutes`; если `rto_target_minutes` не задан —
`rto_breached = null`, штраф не начисляется.

### 2.3 Формула

```
revenue_loss_kzt        = downtime_hours × revenue_loss_per_hour_kzt
rto_breach_penalty_kzt  = rto_breach_penalty_kzt, если rto_breached = true, иначе 0
incident_fixed_cost_kzt = incident_fixed_cost_kzt, если сервис затронут, иначе 0
loss_kzt = revenue_loss_kzt + rto_breach_penalty_kzt + incident_fixed_cost_kzt
```

### 2.4 Неполные и отсутствующие параметры

Незаданное поле никогда не считается нулём в ответе: в разбивке оно `null` и в `loss_kzt` не входит.
`missing_parameters` перечисляет все незаданные из трёх полей независимо от того, применилось бы
поле в этом событии (штраф без RTO, фикс. затраты незатронутого сервиса) — от этого зависит
`total.complete`.

* Сервис **без параметров** — нет строки в `business_service_financials` или все три поля
  (`revenue_loss_per_hour_kzt`, `incident_fixed_cost_kzt`, `rto_breach_penalty_kzt`) `NULL`:
  `status = "no_parameters"`, все суммы сервиса `null`, пометка `service_without_parameters`.
* Задана часть полей: `status = "calculated"`, незаданные составляющие = `null` в разбивке и не
  входят в `loss_kzt`; их имена — в `missing_parameters`, пометка `partial_parameters`.

### 2.5 Потеря данных

Не рассчитывается: движок не моделирует RPO (`simulated_data_loss_minutes = null`). У каждого
сервиса `data_loss = "not_calculated"`, у блока — пометка `data_loss_not_calculated`. Значение
`data_loss_cost_per_hour_kzt` попадает в `params_snapshot`, но в формулы не входит.

### 2.6 Итог по событию

`total.loss_kzt` = сумма `loss_kzt` сервисов со статусом `calculated`. Если таких нет — `null`.
`total.complete = true`, только если у всех сервисов модели статус `calculated` и
`missing_parameters` пуст.

## 3. Блок `financial` в документе результата

Добавляется в `result_document` новых результатов (`schema_version` остаётся `"1.1"`, блок
аддитивный). Пример (детерминированный режим):

```json
"financial": {
  "method_version": "FIN-1.0",
  "currency": "KZT",
  "mode": "deterministic",
  "is_synthetic": true,
  "params_snapshot": {
    "services": [
      {"service_id": "…", "revenue_loss_per_hour_kzt": "1500000.00", "data_loss_cost_per_hour_kzt": null,
       "incident_fixed_cost_kzt": "2000000.00", "rto_breach_penalty_kzt": "5000000.00",
       "is_synthetic": true, "row_version": 3}
    ],
    "control_set": {"control_set_id": "…", "implementation_cost_kzt": "12000000.00",
                    "annual_maintenance_kzt": "3000000.00", "is_synthetic": true, "row_version": 1}
  },
  "services": [
    {"service_id": "…", "status": "calculated", "affected": true,
     "downtime_minutes": "90", "downtime_hours": "1.5000", "unrecovered_to_horizon": false,
     "rto_target_minutes": 60, "rto_breached": true,
     "revenue_loss_kzt": "2250000.00", "rto_breach_penalty_kzt": "5000000.00",
     "incident_fixed_cost_kzt": "2000000.00", "loss_kzt": "9250000.00",
     "missing_parameters": [], "data_loss": "not_calculated",
     "monte_carlo": null}
  ],
  "total": {"loss_kzt": "9250000.00", "mean_kzt": null, "p50_kzt": null, "p90_kzt": null, "p95_kzt": null,
            "services_calculated": 1, "services_without_parameters": 0, "complete": true},
  "notes": ["data_loss_not_calculated", "deterministic_conditional"]
}
```

* `params_snapshot.services` — строки параметров всех сервисов модели на момент запуска (сервис
  без строки — все поля `null`, `row_version: null`); `control_set` — параметры набора мер
  запуска (`null` у запуска без мер или если строки нет).
* `is_synthetic` = есть хотя бы одна строка параметров с `is_synthetic = true` (тогда пометка
  `synthetic_parameters`).
* Если у модели нет ни одной строки параметров, блок всё равно пишется: все сервисы
  `no_parameters`, `total.loss_kzt = null`, пометка `no_parameters_in_model`.

### 3.1 Монте-Карло

Ущерб считается по §2 **для каждой итерации** (её `service_results`), в памяти держится только
список сумм на итерацию (число итераций × число сервисов значений), в документ пишутся только
агрегаты:

* знаменатель долей — число итераций; `rto_breach_share` — доля итераций с `rto_breached = true`
  (итерации с `null` не считаются нарушением); сервис `no_parameters` в денежные агрегаты не входит,
  доли считаются и для него;
* у каждого сервиса `monte_carlo = {"mean_kzt","p50_kzt","p90_kzt","p95_kzt","affected_share",
  "unrecovered_share","rto_breach_share"}`; разбивка (`revenue_loss_kzt` и т. п.),
  `downtime_*`, `rto_breached`, `unrecovered_to_horizon` в режиме Монте-Карло — `null`,
  `loss_kzt` = `mean_kzt`;
* `total.mean_kzt / p50_kzt / p90_kzt / p95_kzt` — по сумме итерации (сумма сервисов
  `calculated`); `total.loss_kzt = total.mean_kzt`;
* квантили — та же линейная интерполяция, что `monte_carlo._quantile` для `impact_score`;
* `unrecovered_to_horizon` хотя бы в одной итерации → пометка `unrecovered_to_horizon` у блока.

Отдельные итерации не хранятся (лимит памяти API 512 МиБ; `results` движка и так в памяти).

### 3.2 Округление и формат

* Вычисления — `Decimal` без промежуточного округления.
* Суммы сервиса за событие округляются до 0,01 ₸ (`ROUND_HALF_UP`); итог = сумма уже
  округлённых сумм сервисов (в Монте-Карло `total` считается по неокруглённым суммам итераций,
  поэтому может отличаться от суммы средних сервисов на несколько тиын). Агрегаты Монте-Карло (mean, квантили) считаются по
  неокруглённым суммам итераций и округляются до 0,01 ₸.
* `downtime_hours` — 4 знака, доли (`*_share`) — 6 знаков.
* В JSON суммы — десятичные строки (как остальные `Decimal` документа), 2 знака после точки.
* Интерфейс показывает ₸ в формате `ru-RU`: пробел — разделитель тысяч, запятая — дробная часть,
  целые тенге без копеек на карточках, с копейками — в таблице разбивки (`9 250 000 ₸`).

### 3.3 Контрольная сумма и старые результаты

* `result_checksum = sha256(canonical JSON(result_document))` считается один раз при записи
  (`simulation_service.execute_run`) и при чтении не пересчитывается. Новый блок входит в
  документ **до** вычисления суммы — результат вместе с `params_snapshot` неизменяем.
* Старые документы не меняются: в БД блока нет, их `result_checksum` остаётся верным. При чтении
  (`GET /simulation-runs/{id}/result`, экспорт, сравнение, LLM-объяснение) API подставляет
  `financial: null` в ответ, как `execution_semantics` — производное поле ответа, не хранимое.
  UI показывает «нет данных — результат рассчитан до FIN-1.0».
* Существующие строки `assumptions` движка не меняются и не дополняются; всё про финансы — в
  `financial.notes`.

## 4. ALE в реестре рисков

Расчёт при чтении риска (не хранится). Ущерб за событие (SLE) — `financial.total.loss_kzt`
результата `source_run_id` риска (в Монте-Карло это среднее).

```
частота = annual_frequency последней оценки,
          если NULL — по шкале likelihood: 1→0,1; 2→0,3; 3→1; 4→3; 5→10   (пометка «по шкале»)
остаточная частота = residual_annual_frequency,
          если NULL и задан residual_likelihood — по той же шкале от residual_likelihood
ALE            = частота × SLE
остаточный ALE = остаточная частота × SLE
снижение ALE   = ALE − остаточный ALE
```

* Меры в реестре учитываются через частоту (у риска нет «запуска с мерами»); эффект мер на сам
  ущерб показывает сравнение (§5). Пометка `residual_uses_inherent_loss`.
* Нет оценки — всё `null` (`no_assessment`); нет `source_run_id` — `null` (`no_source_run`);
  у результата нет блока или `total.loss_kzt = null` — `null` (`source_run_without_financial`).
* Округление ALE — 0,01 ₸ `ROUND_HALF_UP`; частота — как задана (до 4 знаков).

## 5. ROSI и окупаемость в сравнении «без мер / с мерами»

Сравнение — пара запусков с одинаковыми входами и seed (`PAIRED-SEED-1.0`). Частота события —
по выбору в запросе: `annual_frequency` **или** `risk_id` (частота последней оценки риска по §4,
исходная, не остаточная; у риска нет оценки — 409 `comparison.risk_not_assessed`, риска нет в
организации — 404 `comparison.risk_not_found`); оба сразу — 422. Ничего не задано — 1 событие в год
(`frequency_assumed_one_per_year`).

```
ΔALE       = частота × (SLE без мер − SLE с мерами)
затраты    = implementation_cost_kzt + annual_maintenance_kzt     (первый год, из params_snapshot
                                                                  запуска с мерами)
ROSI       = (ΔALE − затраты) / затраты                            (первый год; 4 знака, ROUND_HALF_UP)
окупаемость (лет) = implementation_cost_kzt / (ΔALE − annual_maintenance_kzt)   (2 знака)
                    если ΔALE − annual_maintenance_kzt ≤ 0 → null, pays_back = false («не окупается»)
```

* Не заданы обе стоимости или их сумма 0 → `rosi`, `rosi_percent`, `payback_years`, `pays_back` =
  `null` (`control_costs_not_set`).
* `pays_back = false` ⇔ затраты заданы и ΔALE − обслуживание ≤ 0 (пометка `not_paying_back`).
  Не задана стоимость внедрения, а ΔALE − обслуживание > 0 → `pays_back = true`,
  `payback_years = null`.
* Не задано одно из полей — считается только заданное, пометка `partial_control_costs`.
* У любого из запусков нет блока или SLE `null` → `financial: null` в сравнении.

Блок `financial` ответа сравнения:

```json
{"method_version": "FIN-1.0", "currency": "KZT",
 "annual_frequency": "3", "annual_frequency_source": "risk_likelihood_scale", "risk_id": "…",
 "baseline_loss_kzt": "…", "treated_loss_kzt": "…", "loss_reduction_kzt": "…",
 "baseline_ale_kzt": "…", "treated_ale_kzt": "…", "ale_reduction_kzt": "33750000.00",
 "implementation_cost_kzt": "12000000.00", "annual_maintenance_kzt": "3000000.00", "first_year_cost_kzt": "15000000.00",
 "rosi": "1.2500", "rosi_percent": "125.00", "payback_years": "0.39", "pays_back": true,
 "notes": []}
```

`annual_frequency_source`: `request` | `risk_assessment` | `risk_likelihood_scale` | `assumed_one_per_year`.

## 6. Пометки (`notes`) — коды и тексты интерфейса

Сервер отдаёт только коды; тексты — словари интерфейса (RU основной, EN/KK переводы).

| Код | Текст (RU) |
|---|---|
| `data_loss_not_calculated` | Потери данных не рассчитываются: модель не оценивает RPO. |
| `deterministic_conditional` | Детерминированный расчёт: ущерб при условии, что исходные отказы произошли. Это не ожидаемое значение. |
| `service_without_parameters` | Для части сервисов не заданы финансовые параметры — их ущерб не рассчитан. |
| `partial_parameters` | Часть параметров сервиса не задана — эти составляющие ущерба не учтены. |
| `unrecovered_to_horizon` | Сервис не восстановлен к концу сценария — простой посчитан до горизонта моделирования; ущерб занижен. |
| `no_parameters_in_model` | Финансовые параметры модели не заданы. |
| `synthetic_parameters` | Финансовые параметры синтетические (демонстрационные). |
| `frequency_from_likelihood_scale` | Частота взята по шкале вероятности: 1→0,1; 2→0,3; 3→1; 4→3; 5→10 событий в год. |
| `residual_uses_inherent_loss` | Остаточный ALE считается с тем же ущербом за событие; меры учтены через частоту. |
| `no_assessment` | Нет оценки риска — ALE не рассчитан. |
| `no_source_run` | Риск не связан с запуском моделирования — ALE не рассчитан. |
| `source_run_without_financial` | В результате запуска нет финансовой оценки — ALE не рассчитан. |
| `frequency_assumed_one_per_year` | Частота не задана — принято 1 событие в год. |
| `control_costs_not_set` | Стоимость мер не задана — ROSI не рассчитан. |
| `partial_control_costs` | Задана только часть стоимости мер. |
| `not_paying_back` | Не окупается: снижение ALE не покрывает обслуживание. |

Коды ошибок API: `financials.version_conflict`, `financials.model_archived` (409),
`comparison.risk_not_found` (404), `comparison.risk_not_assessed` (409).

## 7. Что вне FIN-1.0

Потери данных (RPO), дисконтирование и многолетний ROSI, валюты кроме KZT, хранение итераций
Монте-Карло, пересчёт старых результатов.
