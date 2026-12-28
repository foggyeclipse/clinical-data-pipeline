#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Render user-facing HTML reports from verification results."""

from collections import Counter
from datetime import datetime
from html import escape
from pathlib import Path

LABELS = {
    "COMPLIANT": ("Соответствует условиям КР", "ok"),
    "NON_COMPLIANT": ("Выявлено несоответствие", "bad"),
    "INSUFFICIENT_DATA": ("Недостаточно данных", "warn"),
    "PARTIALLY_ASSESSED": ("Частично оценена", "warn"),
    "NOT_APPLICABLE": ("Нет применимых условий", "muted"),
    "SKIPPED": ("Не оценивалась", "muted"),
    "NO_DATA": ("Данные не найдены", "warn"),
    "ERROR": ("Ошибка обработки", "bad"),
}
CHECK_LABELS = {
    "MATCH": ("Условие применения выполнено", "ok"),
    "NO_MATCH": ("Условие применения не выполнено", "muted"),
    "INSUFFICIENT": ("Нужны дополнительные данные", "warn"),
    "APPLICABILITY_UNKNOWN": ("Применимость не установлена", "warn"),
}
CONTRAINDICATION_CHECK_LABELS = {
    "MATCH": ("Признаки противопоказания выявлены", "bad"),
    "NO_MATCH": ("Признаки противопоказания не выявлены", "muted"),
    "INSUFFICIENT": ("Недостаточно данных для оценки противопоказания", "warn"),
    "APPLICABILITY_UNKNOWN": ("Применимость противопоказания не установлена", "warn"),
}

# Values come from pipeline.cpg_common and ontology rdfs:label values.
# This is a presentation layer; source values and classification logic remain unchanged.
RELAPSE_TYPE_LABELS = {
    "PlatinumSensitive": "Платиночувствительный рецидив",
    "PlatinumSensitiveRelapse": "Платиночувствительный рецидив",
    "PlatinumResistant": "Платинорезистентный рецидив",
    "PlatinumResistantRelapse": "Платинорезистентный рецидив",
    "PlatinumRefractory": "Платинорефрактерный рецидив",
    "PlatinumRefractoryRelapse": "Платинорефрактерный рецидив",
}
# Readable labels for common conditions in the pilot scope.
# The full source identifier remains available in the technical details.
CONDITION_DISPLAY_LABELS = {
    "Condition_OC_PlatResistant_Olaparib_Contraindicated":
        "Применение олапариба при платинорезистентном или платинорефрактерном рецидиве",
    "Condition_OC_StageI_II_Olaparib_Contraindicated":
        "Применение олапариба при I–II стадии рака яичников",
    "Condition_OC_OverTreatment_Contraindicated":
        "Превышение максимального числа курсов химиотерапии",
    "Condition_OC_FirstLine_NonPlatinumMono_Contraindicated":
        "Бесплатиновая монохимиотерапия в первой линии при IC+",
    "Condition_OC_Olaparib_NoPlatinum_Contraindicated":
        "Назначение олапариба без предшествующей платиносодержащей химиотерапии",
}

FIELD_LABELS = {
    "response_to_last_platinum": "сведения об ответе на последнюю платиновую терапию",
    "brca": "статус BRCA",
    "pfi": "данные для оценки бесплатинового интервала (PFI)",
    "relapse.platinumFreeInterval": "данные для оценки бесплатинового интервала (PFI)",
    "relapse.type": "тип рецидива",
    "maintenance_status": "подтверждение поддерживающего режима терапии",
    "progression_date": "подтверждённая дата прогрессирования",
    "last_platinum_administration_date": "дата последнего введения платины",
    "relapse_type": "тип рецидива",
    "histology": "гистологический тип опухоли",
    "histology_code": "код морфологии",
    "histology.code": "код морфологии",
    "grade": "степень дифференцировки (Grade)",
    "histology.grade": "степень дифференцировки (Grade)",
    "stage": "стадия заболевания",
    "platinum_history.status": "подтверждение полноты истории платиносодержащей терапии",
    "biomarkers (нет записи о BRCA-тесте)": "результат общего BRCA-тестирования (без разделения BRCA1/BRCA2)",
    "histology.mapping_review": "экспертная проверка сопоставления морфологии",
    "response_to_first_line": "сведения об ответе на первую линию терапии",
    "prior_platinum_with_bevacizumab": "платина с бевацизумабом в первой линии",
    "HRD": "статус HRD",
    "same_diagnosis_episode_crosswalk": "связь случая с эпизодом диагноза",
    "platinum_history.status": "подтверждение полноты истории платины",
    "line_context": "контекст линии терапии",
}

RESPONSE_SOURCE_REASON_LABELS = {
    "current_RSS_query_and_loaded_PRR_tables_do_not_expose_a_linked_RECIST_assessment":
        "В доступных источниках нет оценки ответа, связанной с последней платиновой схемой.",
    "no_linked_RECIST_assessment":
        "В доступных источниках нет оценки ответа, связанной с последней платиновой схемой.",
}

EVENT_TYPE_LABELS = {
    "DIAGNOSTIC_TEST_RESULT": "диагностические исследования",
    "DRUG_ADMINISTRATION": "введения препаратов",
    "PLATINUM_ADMINISTRATION": "введения препаратов платины",
    "TUMOR_PROCESS_STATE": "записи о состоянии опухолевого процесса",
    "PRR_CHEMOTHERAPY_COURSE": "курсы химиотерапии из ПРР",
}

CANDIDATE_REASON_LABELS = {
    "adapted_temporal_proxy_used_with_explicit_label":
        "Ориентировочная оценка применяется в адаптированной проверке и не является подтверждённой датой прогрессирования.",
    "legacy_temporal_proxy_retained_for_expert_review_only":
        "В исходной версии оценка сохранялась отдельно; в текущей адаптированной политике она используется только как явно помеченный proxy.",
    "adapted_proxy_requires_last_platinum_date_and_a_later_scheme_start":
        "Для оценки нужны дата платины и дата начала последующей схемы.",
    "next_scheme_start_is_not_confirmed_progression_date":
        "Начало следующей схемы не подтверждает дату прогрессирования.",
    "not_a_KR547_PFI_value":
        "Оценка не является клинически подтверждённым PFI из КР-547.",
    "30_day_month_approximation":
        "Расчёт использует условную длительность месяца в 30 дней.",
}

CANDIDATE_STATUS_LABELS = {
    "CANDIDATE": "Ориентировочная оценка",
    "INCOMPLETE_CANDIDATE": "Недостаточно данных для оценки",
    "UNRESOLVED": "Требует уточнения",
}


def _e(value) -> str:
    if value is None or value == "":
        return "Не указано"
    if isinstance(value, (list, tuple, set)):
        return ", ".join(_e(v) for v in value)
    if isinstance(value, dict):
        return "; ".join(f"{_e(k)}: {_e(v)}" for k, v in value.items())
    return escape(str(value))


def _status(value: str) -> str:
    label, css = LABELS.get(value, (value or "Статус не определён", "muted"))
    return f'<span class="pill {css}">{escape(label)}</span>'


def _check_status(value: str, condition_type: str | None = None) -> str:
    labels = CONTRAINDICATION_CHECK_LABELS if condition_type == "contraindication" else CHECK_LABELS
    label, css = labels.get(value, (value or "Не определено", "muted"))
    return f'<span class="pill {css}">{escape(label)}</span>'


def _relapse_type_fact(value) -> str:
    """Display a clinical label while retaining the source enum for audit."""
    if value is None or value == "":
        return _fact("Тип рецидива", "Не определён: недостаточно данных")
    raw = str(value)
    label = RELAPSE_TYPE_LABELS.get(raw)
    if label is None:
        # Do not display an unknown machine code as a clinical term.
        label = "Значение не распознано системой"
        technical = (f'<details class="technical-details"><summary>Исходное значение</summary>'
                     f'<div><code>{_e(raw)}</code></div></details>')
    elif raw == label:
        technical = ""
    else:
        technical = (f'<details class="technical-details"><summary>Исходное значение</summary>'
                     f'<div><code>{_e(raw)}</code></div></details>')
    return (f'<div class="fact"><span class="fact-label">Тип рецидива</span>'
            f'<span class="fact-value">{_e(label)}{technical}</span></div>')


def _human_fields(values) -> str:
    if not values:
        return ""
    if not isinstance(values, (list, tuple, set)):
        values = [values]
    return ", ".join(FIELD_LABELS.get(str(v), str(v).replace("_", " ")) for v in values)


def _metric(value, label, hint="") -> str:
    hint_html = f'<span class="metric-hint">{_e(hint)}</span>' if hint else ""
    return f'<div class="metric"><strong>{_e(value)}</strong><span>{escape(label)}</span>{hint_html}</div>'


def _page(title: str, body: str) -> str:
    generated = datetime.now().astimezone().strftime("%d.%m.%Y, %H:%M %Z")
    return f'''<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light"><title>{escape(title)}</title>
<style>
:root{{--ink:#18283f;--muted:#66758a;--line:#e4eaf1;--canvas:#f4f7fb;--surface:#fff;--navy:#183b63;--blue:#2866a6;--soft-blue:#eef5fc;--green:#16734a;--red:#a63838;--amber:#946200}}
*{{box-sizing:border-box}}html{{scroll-behavior:smooth}}body{{margin:0;background:var(--canvas);color:var(--ink);font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Arial,sans-serif;-webkit-font-smoothing:antialiased}}
a{{color:var(--blue);text-decoration:none;font-weight:650}}a:hover{{text-decoration:underline}}
.topbar{{position:relative;overflow:hidden;background:linear-gradient(118deg,#142c49 0%,#1d4773 58%,#28649a 100%);color:#fff;padding:34px 26px 38px}}
.topbar:after{{content:"";position:absolute;width:420px;height:420px;border:1px solid rgba(255,255,255,.09);border-radius:50%;right:-110px;top:-245px;box-shadow:0 0 0 38px rgba(255,255,255,.025),0 0 0 82px rgba(255,255,255,.02)}}
.topbar-inner,main,.footer-inner{{max-width:1280px;margin:0 auto;position:relative;z-index:1}}.eyebrow{{font-size:10px;text-transform:uppercase;letter-spacing:.16em;font-weight:750;color:#c5d8ee;margin-bottom:10px}}
h1{{font-size:32px;line-height:1.18;letter-spacing:-.035em;margin:0 0 10px;color:inherit;font-weight:720}}.subtitle{{color:#d8e5f3;font-size:13px;max-width:900px}}
main{{padding:26px 24px 48px}}.section{{background:var(--surface);border:1px solid var(--line);border-radius:15px;padding:25px;margin:0 0 18px;box-shadow:0 3px 14px rgba(27,48,78,.035)}}
h2{{font-size:18px;line-height:1.35;margin:0 0 6px;letter-spacing:-.018em;color:#1c3554}}h3{{font-size:14px;margin:22px 0 7px;color:#294767}}.section-intro{{color:var(--muted);font-size:12px;margin:0 0 18px;max-width:950px}}
.overview{{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(270px,.75fr);gap:20px;align-items:stretch}}.verdict-panel{{padding:20px 21px;border-radius:12px;background:linear-gradient(145deg,#f1f6fc,#f8fbff);border:1px solid #dce8f6}}.verdict-panel p{{margin:9px 0 0;color:#435a75;font-size:12px}}
.pill{{display:inline-flex;align-items:center;padding:5px 10px;border-radius:7px;font-size:10px;line-height:1.4;font-weight:750;letter-spacing:.015em;white-space:normal}}.ok{{background:#e5f5ec;color:var(--green)}}.bad{{background:#fcebea;color:var(--red)}}.warn{{background:#fff3d8;color:var(--amber)}}.muted{{background:#edf1f6;color:#53647a}}
.metrics{{display:grid;grid-template-columns:repeat(auto-fit,minmax(145px,1fr));gap:10px;margin-top:20px}}.metric{{min-height:100px;padding:15px 16px;border:1px solid var(--line);border-radius:11px;background:#fcfdff;position:relative;overflow:hidden}}.metric:before{{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:#b9cde2}}.metric strong{{display:block;font-size:28px;line-height:1.15;letter-spacing:-.04em;color:var(--navy);margin-bottom:7px;font-variant-numeric:tabular-nums}}.metric span{{display:block;font-size:11px;font-weight:700;color:#40536d}}.metric .metric-hint{{font-size:10px;font-weight:400;color:var(--muted);margin-top:3px}}
.notice{{margin-top:17px;padding:13px 15px;border-radius:9px;background:#f6f9fd;border:1px solid #e1eaf4;color:#4b6079;font-size:12px}}.notice b{{color:#294767}}
.context-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 28px}}.fact{{display:flex;justify-content:space-between;gap:14px;padding:12px 0;border-bottom:1px solid #edf0f4}}.fact-label{{color:var(--muted);font-size:12px}}.fact-value{{font-weight:650;text-align:right;font-size:12px;overflow-wrap:anywhere;color:#2d4059}}.fact-note{{display:block;margin-top:3px;color:var(--muted);font-size:10px;font-weight:400;line-height:1.4}}
.missing-box{{margin-top:18px;padding:15px 17px;border-radius:10px;background:#fff9ed;border:1px solid #f1e2bd}}.missing-box strong{{display:block;color:#795500;margin-bottom:5px;font-size:12px}}.missing-box p{{margin:0;color:#665020;font-size:12px}}
.scheme{{border:1px solid var(--line);border-radius:12px;margin:11px 0;overflow:hidden;background:#fff;transition:border-color .15s,box-shadow .15s}}.scheme[open]{{border-color:#cbd9e8;box-shadow:0 4px 14px rgba(27,48,78,.045)}}.scheme summary{{list-style:none;cursor:pointer;display:grid;grid-template-columns:minmax(0,1fr) 230px 20px;align-items:center;column-gap:14px;padding:16px 18px;background:#fbfcfe}}.scheme summary::-webkit-details-marker{{display:none}}.scheme summary:after{{content:"＋";color:#718198;font-size:17px;font-weight:400;margin-left:0;justify-self:end}}.scheme[open] summary:after{{content:"−"}}.scheme summary>span:first-child{{min-width:0}}.scheme summary>.pill{{justify-self:center;min-width:0;text-align:center}}.scheme-title{{font-weight:750;color:var(--navy);font-size:13px}}.scheme-sub{{display:block;color:var(--muted);font-size:11px;font-weight:400;margin-top:3px}}.scheme-content{{padding:18px;border-top:1px solid var(--line)}}.scheme-meta{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:15px 20px;margin-bottom:15px}}.meta-item{{font-size:12px;color:#2d4059;overflow-wrap:anywhere}}.meta-item b{{display:block;color:var(--muted);font-size:9px;text-transform:uppercase;letter-spacing:.08em;margin-bottom:3px}}
.reason{{padding:13px 15px;background:#f5f8fc;border-left:3px solid #9bb8d7;border-radius:0 8px 8px 0;font-size:12px;margin:13px 0;color:#40536d;line-height:1.65}}.reason-label{{display:block;font-size:10px;font-weight:800;letter-spacing:.045em;text-transform:uppercase;color:#60758f;margin-bottom:5px}}.reason-text{{overflow-wrap:break-word;word-break:normal}}.reason .technical-details{{margin-top:9px}}
.table-wrap{{overflow-x:auto;border:1px solid var(--line);border-radius:10px;margin-top:13px}}table{{width:100%;border-collapse:separate;border-spacing:0;font-size:11px;min-width:720px}}th,td{{padding:12px 13px;text-align:left;border-bottom:1px solid #edf0f4;vertical-align:top}}th{{background:#f6f8fb;color:#586b83;font-size:9px;text-transform:uppercase;letter-spacing:.07em;font-weight:800;white-space:nowrap}}tr:last-child td{{border-bottom:0}}td{{overflow-wrap:anywhere}}.checks-table{{min-width:960px;table-layout:fixed}}.checks-table th{{white-space:normal;line-height:1.35}}.checks-table th:nth-child(1),.checks-table td:nth-child(1){{width:36%}}.checks-table th:nth-child(2),.checks-table td:nth-child(2){{width:13%}}.checks-table th:nth-child(3),.checks-table td:nth-child(3){{width:15%}}.checks-table th:nth-child(4),.checks-table td:nth-child(4){{width:18%}}.checks-table th:nth-child(5),.checks-table td:nth-child(5){{width:18%}}.condition-name{{font-weight:700;color:var(--navy);margin-bottom:3px;line-height:1.45;overflow-wrap:break-word}}.reference{{color:var(--muted);font-size:10px}}.technical-details{{margin-top:7px;color:var(--muted);font-size:10px}}.technical-details summary{{cursor:pointer;color:#62758d;font-weight:650;list-style-position:inside}}.technical-details>div{{margin:5px 0 0 14px;overflow-wrap:anywhere}}.technical-details code{{font:10px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;color:#52637b;background:#f1f4f8;padding:2px 4px;border-radius:4px}}
.batch-table{{min-width:1320px;table-layout:fixed}}.batch-table th{{white-space:normal;line-height:1.35}}.batch-table td{{font-size:12px;overflow-wrap:anywhere}}.batch-table th:nth-child(1),.batch-table td:nth-child(1){{width:14%}}.batch-table th:nth-child(2),.batch-table td:nth-child(2){{width:12%;padding-left:20px}}.batch-table th:nth-child(3),.batch-table td:nth-child(3){{width:12%}}.batch-table th:nth-child(4),.batch-table td:nth-child(4){{width:12%}}.batch-table th:nth-child(5),.batch-table td:nth-child(5){{width:18%}}.batch-table th:nth-child(6),.batch-table td:nth-child(6){{width:24%}}.batch-table th:nth-child(7),.batch-table td:nth-child(7){{width:8%}}.batch-reason{{line-height:1.55;color:#40536d}}.batch-reason>div{{overflow-wrap:anywhere;word-break:normal}}.batch-reason-summary{{font-weight:650;color:#304761;line-height:1.45}}.batch-reason-gap{{margin-top:5px;color:#66758a;font-size:11px;line-height:1.45}}.batch-reason-details{{margin-top:8px}}.batch-table td:first-child b{{white-space:nowrap;font-variant-numeric:tabular-nums}}.batch-table tbody tr:hover td{{background:#f9fbfe}}.scheme-list{{font-size:11px;color:var(--muted);line-height:1.7}}.missing-fields-table{{width:100%;min-width:540px;table-layout:fixed}}.missing-fields-table th:first-child,.missing-fields-table td:first-child{{width:auto}}.missing-fields-table th:last-child,.missing-fields-table td:last-child{{width:120px;text-align:center;white-space:nowrap}}.missing-fields-table td:first-child{{color:#40536d;overflow-wrap:normal;word-break:normal}}.missing-fields-table td:last-child{{font-variant-numeric:tabular-nums;font-weight:700;color:#294767}}.empty{{padding:25px;text-align:center;color:var(--muted);background:#fafbfd;border:1px dashed #dce4ed;border-radius:10px;font-size:12px}}
.rule-gap-list{{list-style:none;padding:0;margin:0;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px 12px}}.rule-gap-list li{{min-height:54px;padding:10px 13px;border:1px solid var(--line);border-radius:9px;background:#fbfcfe;display:flex;align-items:center;justify-content:space-between;gap:12px}}.rule-gap-label{{min-width:0;font-size:12px;line-height:1.4;color:#40536d;overflow-wrap:anywhere}}.rule-gap-count{{flex:0 0 42px;min-height:28px;display:grid;place-items:center;border-radius:999px;background:var(--soft-blue);color:var(--navy);font-size:12px;font-weight:750;font-variant-numeric:tabular-nums}}.policy-help{{margin:13px 0 19px;border:1px solid #dce7f3;border-radius:9px;background:#f8fbff;color:#4b6079;font-size:12px}}.policy-help summary{{padding:10px 13px;cursor:pointer;color:#294767;font-weight:700;list-style-position:inside}}.policy-help>div{{padding:0 14px 12px 30px;line-height:1.55}}.policy-help p{{margin:6px 0}}
.legend{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 12px;margin-top:15px}}.legend-item{{display:flex;flex-direction:column;align-items:flex-start;gap:9px;min-height:118px;font-size:11px;color:#52637b;padding:13px 14px;border:1px solid #edf0f4;border-radius:9px;background:#fcfdff}}.legend-item .pill{{justify-self:start;white-space:nowrap}}.legend-item p{{margin:0;min-width:0;line-height:1.5}}.distribution{{margin-top:19px;padding-top:17px;border-top:1px solid var(--line)}}.distribution-title{{font-size:11px;font-weight:750;color:#40536d;margin-bottom:10px}}.distribution-bar{{display:flex;height:13px;overflow:hidden;border-radius:99px;background:#edf1f6}}.distribution-bar span{{display:block;min-width:0}}.distribution-legend{{display:flex;flex-wrap:wrap;gap:8px 16px;margin-top:10px}}.distribution-legend span{{font-size:10px;color:#5d6e83;display:inline-flex;align-items:center;gap:6px}}.distribution-legend i{{display:inline-block;width:8px;height:8px;border-radius:2px}}
.footer{{padding:0 24px 27px;color:var(--muted);font-size:10px}}.footer-inner{{border-top:1px solid #dce3ed;padding-top:14px;display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap}}
@media(max-width:760px){{.legend-item{{grid-template-columns:1fr;gap:6px}}.scheme summary{{grid-template-columns:minmax(0,1fr) 185px 18px}}.topbar{{padding:25px 18px 28px}}main{{padding:15px 12px 30px}}.section{{padding:17px;margin-bottom:13px}}h1{{font-size:25px}}.overview{{grid-template-columns:1fr}}.context-grid,.scheme-meta{{grid-template-columns:1fr}}.rule-gap-list{{grid-template-columns:1fr}}.fact{{align-items:flex-start}}.fact-value{{max-width:58%}}.metrics{{grid-template-columns:repeat(2,minmax(0,1fr))}}.scheme summary{{align-items:flex-start;padding:14px}}.footer{{padding:0 12px 22px}}}}
@media print{{body{{background:#fff;font-size:10pt}}.topbar{{background:#fff;color:var(--ink);padding:0 0 15px;border-bottom:2px solid var(--navy)}}.topbar:after{{display:none}}.eyebrow,.subtitle{{color:var(--muted)}}main{{padding:14px 0}}.section{{box-shadow:none;break-inside:avoid;padding:14px}}.scheme{{break-inside:avoid}}.scheme:not([open]) .scheme-content{{display:block}}.footer{{padding:0}}a{{color:inherit}}.distribution-bar{{print-color-adjust:exact;-webkit-print-color-adjust:exact}}}}
</style></head><body>{body}
<footer class="footer"><div class="footer-inner"><span>Сформировано автоматически: {generated}</span><span>Инструмент поддержки экспертной проверки · Не является самостоятельным медицинским заключением</span></div></footer></body></html>'''


def _header(title: str, subtitle: str, eyebrow="ОТЧЁТ АНАЛИТИЧЕСКОЙ СИСТЕМЫ") -> str:
    return (f'<header class="topbar"><div class="topbar-inner"><div class="eyebrow">{escape(eyebrow)}</div>'
            f'<h1>{escape(title)}</h1><div class="subtitle">{subtitle}</div></div></header>')


def _fact(label, value) -> str:
    return f'<div class="fact"><span class="fact-label">{escape(label)}</span><span class="fact-value">{_e(value)}</span></div>'


def _brca_fact(pipeline: dict, checked_value=None) -> str:
    """Display the combined BRCA marker without relabeling it as BRCA1 or BRCA2."""
    biomarkers = pipeline.get("biomarkers") or []
    biomarker = next((item for item in biomarkers
                      if str(item.get("gene") or "").upper() == "BRCA"), None)
    meta = pipeline.get("_biomarkers_meta") or {}
    state = meta.get("brca_state")

    if state == "ConflictingResults":
        value = "Противоречивые результаты; статус не определён"
    elif state == "PerformedNoResult":
        value = "Исследование зарегистрировано, результат отсутствует"
    elif state == "PerformedUninterpretable":
        value = "Исследование зарегистрировано, результат не интерпретирован"
    elif biomarker and biomarker.get("status") == "Mutated":
        value = "Положительный результат: мутации BRCA выявлены"
    elif biomarker and biomarker.get("status") == "WildType":
        value = "Отрицательный результат: мутации BRCA не выявлены"
    elif checked_value:
        value = str(checked_value)
    else:
        value = "Не указано"
    note = ""
    if state == "NoRecord" or (not biomarker and not checked_value and state is None):
        note = '<span class="fact-note">В доступных данных результата нет</span>'
    elif biomarker and str(biomarker.get("gene") or "").upper() == "BRCA":
        note = ('<span class="fact-note">Для проверки используется общий показатель группы BRCA1/2; '
                'источник не уточняет конкретный ген</span>')
    technical = []
    for key, label in (("brca_source_code", "Код результата N011"),
                       ("brca_raw_code", "Исходное значение"),
                       ("brca_raw_name", "Название результата"),
                       ("brca_diag_date", "Дата записи"),
                       ("brca_result_source_field", "Поле источника"),
                       ("brca_result_dictionary", "Справочник")):
        item = meta.get(key)
        if item not in (None, ""):
            technical.append(f"<div><b>{escape(label)}:</b> {_e(item)}</div>")
    if technical:
        details = ('<details class="technical-details"><summary>Источник и исходные значения</summary>'
                   + ''.join(technical) + '</details>')
    else:
        details = ""
    return (f'<div class="fact"><span class="fact-label">BRCA</span>'
            f'<span class="fact-value">{_e(value)}{note}{details}</span></div>')


def _diagnosis_display(icd10, description=None) -> str:
    """Format a diagnosis using its clinical label followed by its ICD-10 code."""
    code = str(icd10 or "").strip()
    name = str(description or "").strip()
    if name and code:
        return f"{name} ({code})"
    if name:
        return name
    if code.upper().startswith("C56"):
        return f"Рак яичников ({code})"
    return f"Код МКБ-10: {code}" if code else "Не указано"


def _condition_name(check: dict) -> str:
    condition_id = str(check.get("condition_id") or "")
    label = str(check.get("condition_label") or "").strip()
    if label and label != condition_id:
        return label
    return CONDITION_DISPLAY_LABELS.get(condition_id, "Формализованное условие клинической рекомендации")


def _technical_condition_details(check: dict) -> str:
    details = []
    condition_id = check.get("condition_id")
    requires_text = check.get("requires_text")
    if condition_id:
        details.append(f'<div><b>Идентификатор онтологии:</b> <code>{_e(condition_id)}</code></div>')
    if requires_text:
        details.append(f'<div><b>Формализованная запись условия:</b> {_e(requires_text)}</div>')
    if not details:
        return ""
    return ('<details class="technical-details"><summary>Технические сведения</summary>'
            + ''.join(details) + '</details>')


def _reason_content(reason) -> str:
    """Display clinical wording and retain source codes in the details section."""
    import re

    text = str(reason or "Подробное текстовое обоснование не сформировано.")
    technical_items: list[tuple[str, str]] = []

    # Support ontology identifiers in both [Condition_...] and
    # Condition_... forms without square brackets.
    condition_pattern = re.compile(r"\[?(Condition_[A-Za-z0-9_]+)\]?")

    def replace_condition(match):
        identifier = match.group(1)
        item = ("condition_id", identifier)
        if item not in technical_items:
            technical_items.append(item)
        return CONDITION_DISPLAY_LABELS.get(
            identifier, "формализованное условие клинической рекомендации"
        )

    text = condition_pattern.sub(replace_condition, text)

    # Normalized relapse enums may appear in reason as plain text,
    # rather than as the checked.relapse_type field.
    relapse_pattern = re.compile(
        r"\b(" + "|".join(
            re.escape(value) for value in sorted(RELAPSE_TYPE_LABELS, key=len, reverse=True)
        ) + r")\b"
    )

    def replace_relapse(match):
        raw_value = match.group(1)
        item = ("relapse_type", raw_value)
        if item not in technical_items:
            technical_items.append(item)
        return RELAPSE_TYPE_LABELS[raw_value]

    text = relapse_pattern.sub(replace_relapse, text)

    technical = ""
    if technical_items:
        technical = (
            '<details class="technical-details"><summary>Technical details</summary>'
            + ''.join(
                f'<div><code>{_e(key)}: {_e(value)}</code></div>'
                for key, value in technical_items
            )
            + '</details>'
        )
    return f'<div class="reason-text">{_e(text)}</div>{technical}'


def _scheme_checks(checks) -> str:
    if not checks:
        return '<div class="empty">Для этой схемы подробная детализация условий не сформирована.</div>'
    rows = []
    for check in checks:
        kind = "Противопоказание" if check.get("condition_type") == "contraindication" else "Условие применения"
        name = _condition_name(check)
        missing_parts = []
        if check.get("missing_fields"):
            missing_parts.append(_human_fields(check.get("missing_fields")))
        if check.get("applicability_missing_fields"):
            missing_parts.append(
                "Неизвестна применимость: "
                + _human_fields(check.get("applicability_missing_fields"))
            )
        missing = "; ".join(part for part in missing_parts if part) or "—"
        reference = check.get("guideline_reference") or "Не указано"
        rows.append(
            '<tr>'
            f'<td><div class="condition-name">{_e(name)}</div>{_technical_condition_details(check)}</td>'
            f'<td>{kind}</td><td>{_check_status(check.get("result", ""), check.get("condition_type"))}</td>'
            f'<td>{missing}</td><td>{_e(reference)}</td></tr>'
        )
    return ('<div class="table-wrap"><table class="checks-table"><colgroup><col style="width:36%"><col style="width:13%"><col style="width:15%"><col style="width:18%"><col style="width:18%"></colgroup><thead><tr><th>Клинический критерий</th><th>Тип критерия</th>'
            '<th>Результат проверки</th><th>Недостающие сведения</th><th>Ссылка на рекомендацию</th></tr></thead><tbody>'
            + ''.join(rows) + '</tbody></table></div>')


def _batch_reason_cell(row: dict) -> str:
    """Render a concise summary with expandable verification rationale."""
    verdict = row.get("history_verdict", row.get("verdict", ""))
    reason = str(row.get("reason") or "")
    if verdict == "NON_COMPLIANT":
        summary = "Есть формальное расхождение с реализованным правилом."
        import re
        first_scheme = re.search(r"Первое нарушение — (схема \d+(?: \([^)]*\))?)", reason)
        if first_scheme:
            summary += f" Первое — {first_scheme.group(1)}."
    elif verdict == "INSUFFICIENT_DATA":
        summary = "Для оценки истории не хватает данных."
    elif verdict == "PARTIALLY_ASSESSED":
        summary = "Часть истории оценена; для остальных схем не хватает данных."
    elif verdict == "COMPLIANT":
        summary = "Обнаружено соответствие реализованным условиям."
    elif verdict == "NOT_APPLICABLE":
        summary = "Применимые условия проверки не найдены."
    else:
        summary = "Откройте подробности, чтобы увидеть результат обработки."

    missing = [item.strip() for item in str(row.get("blocking_criteria") or "").split(";")
               if item.strip()]
    unknown = [item.strip() for item in str(row.get("unknown_applicability") or "").split(";")
               if item.strip()]
    gap_parts = []
    for label, fields in (("Не хватает", missing), ("Применимость не установлена", unknown)):
        if fields:
            shown = [_human_fields([item]) for item in fields[:2]]
            if len(fields) > 2:
                shown.append(f"ещё {len(fields) - 2}")
            gap_parts.append(f"{label}: " + ", ".join(shown))

    pfi_note = (
        '<div class="batch-reason-gap">PFI в оценке — ориентировочный.</div>'
        if str(row.get("pfi_basis") or "").startswith("Оценка:") else ""
    )
    gaps_html = (
        f'<div class="batch-reason-gap">{_e(". ".join(gap_parts))}.</div>'
        if gap_parts else ""
    )
    return (
        '<div class="batch-reason">'
        f'<div class="batch-reason-summary">{_e(summary)}</div>'
        + gaps_html + pfi_note
        + '<details class="technical-details batch-reason-details">'
        + '<summary>Основание проверки</summary>'
        + _reason_content(reason)
        + '</details></div>'
    )


def _technical_note(summary: str, items: list[tuple[str, object]]) -> str:
    rows = [f'<div><b>{_e(label)}:</b> {_e(value)}</div>'
            for label, value in items if value not in (None, "", [], {})]
    if not rows:
        return ""
    return ('<details class="technical-details report-footnote"><summary>'
            + _e(summary) + '</summary>' + ''.join(rows) + '</details>')


def write_patient_report(patient_id: str, pipeline: dict, result: dict, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    diagnosis = pipeline.get("diagnosis") or {}
    meta = pipeline.get("_meta") or {}
    summary = result.get("summary") or {}
    verdict = result.get("history_verdict", result.get("verdict", "ERROR"))
    last_verdict = result.get("last_scheme_verdict", "NOT_APPLICABLE")
    diagnosis_text = _diagnosis_display(diagnosis.get("icd10"), diagnosis.get("description"))
    subtitle = f'Идентификатор записи: <b>{_e(patient_id)}</b>' + (f' &nbsp;·&nbsp; Диагноз: <b>{_e(diagnosis_text)}</b>' if diagnosis_text else '')
    body = [_header("Индивидуальный отчёт", subtitle, "РЕЗУЛЬТАТ ПРОВЕРКИ КЛИНИЧЕСКИХ ДАННЫХ"), '<main>']

    body.append('<section class="section"><div class="overview"><div><h2>Итог проверки</h2><p class="section-intro">Сводный результат оценки схем лечения, представленных в доступной истории.</p>'
                f'<div class="status-pair"><div><b>Вся история</b>{_status(verdict)}</div><div><b>Последняя схема</b>{_status(last_verdict)}<p>{_reason_content(result.get("last_scheme_reason"))}</p></div></div><div class="reason"><span class="reason-label">Обоснование по истории</span>{_reason_content(result.get("history_reason", result.get("reason")))}</div></div>'
                '<div class="verdict-panel"><b>Как интерпретировать результат</b><p>Вердикт относится к формализованным условиям клинической рекомендации и доступным данным. Он не заменяет оценку лечащего врача и не характеризует качество медицинской помощи в целом.</p></div></div>')
    metric_items = [
        ("total", "Схем в истории", "Обнаружено в данных"),
        ("checked", "Схем учтено", "Не исключены из подсчёта"),
        ("compliant", "Соответствуют", "Есть совпадение с условием КР"),
        ("non_compliant", "Несоответствия", "Выявлено формальное расхождение"),
        ("insufficient_data", "Неполные данные", "Нужны дополнительные сведения"),
        ("skipped", "Не оценивались", "Не включены в проверку"),
    ]
    body.append('<div class="metrics">' + ''.join(_metric(summary.get(k, 0), label, hint) for k, label, hint in metric_items) + '</div>')
    body.append('<div class="notice"><b>Важно:</b> итоговый статус агрегирует результаты по истории схем. Наличие несоответствия в одной из исторических схем само по себе не означает, что последнее назначение является текущим или что лечение пациента в целом признано ненадлежащим.</div></section>')

    checked = result.get("checked") or {}
    context = [
        ("Оценка интервала без платины (PFI)", checked.get("pfi")),
        ("Основание оценки PFI", checked.get("pfi_basis")),
        ("Морфологический код", checked.get("histology_code")),
        ("Степень дифференцировки (Grade)", checked.get("grade")), ("Ответ на платиновую терапию", checked.get("response")),
        ("Стадия", checked.get("stage")), ("Число посещений в источнике", meta.get("visits_count")),
    ]
    body.append('<section class="section"><h2>Клинические сведения, использованные при проверке</h2><p class="section-intro">Значения ниже отражают сведения, которые система получила и использовала в рамках текущего запуска. Пустое значение означает, что соответствующее поле не было доступно.</p><div class="context-grid">')
    body.append(_brca_fact(pipeline, checked.get("brca")))
    body.extend(_fact(label, value) for label, value in context)
    body.append(_relapse_type_fact(checked.get("relapse_type")))
    body.append('</div>')
    if str(checked.get("pfi_basis") or "").startswith("Оценка:"):
        body.append('<div class="notice"><b>Оценочный показатель:</b> PFI рассчитан до даты начала следующей схемы, поскольку подтверждённая дата прогрессирования в доступных данных отсутствует. Это допущение для анализа реестровых данных, а не подтверждённая клиническая дата.</div>')
    missing = meta.get("missing_fields") or []
    if missing:
        body.append(f'<div class="missing-box"><strong>Сведения, отсутствующие в исходных данных</strong><p>{_e(_human_fields(missing))}. Их отсутствие может ограничивать возможность проверки отдельных критериев.</p></div>')
    response_diag = meta.get("response_assessment") or {}
    if response_diag:
        response_status_labels = {
            "EXPLICITLY_LINKED_RESPONSE_AVAILABLE": "Есть явно связанная оценка ответа",
            "EXPLICIT_RESPONSE_PRESENT_BUT_NOT_LINKED": "Оценка ответа найдена, но не связана с последней платиновой схемой",
            "EXPLICIT_RESPONSE_PRESENT_BUT_UNRESOLVED": "Оценка ответа связана с курсом, но результат неоднозначен",
            "NOT_AVAILABLE_IN_CURRENT_SOURCE_EXTRACT": "В текущей выгрузке нет подходящей оценки ответа",
        }
        response_label = response_status_labels.get(
            str(response_diag.get("status") or ""), "Статус оценки ответа не определён"
        )
        response_reason = RESPONSE_SOURCE_REASON_LABELS.get(
            str(response_diag.get("reason") or ""),
            "Доступные записи не позволяют подтвердить оценку ответа по RECIST 1.1.",
        )
        body.append(
            '<div class="notice"><b>Проверка происхождения сведений об ответе:</b> '
            f'{_e(response_label)}. {_e(response_reason)} '
            'Диагностические признаки и даты лечения не подменяют оценку ответа по RECIST 1.1.</div>'
        )
        body.append(_technical_note("Техническая сноска для проверки проекта", [
            ("Код причины в источниках", response_diag.get("reason")),
            ("Статус оценки ответа", response_diag.get("status")),
        ]))
    timeline = meta.get("clinical_timeline") or {}
    if timeline:
        event_counts = timeline.get("event_counts") or {}
        counts_label = ", ".join(
            f"{_e(EVENT_TYPE_LABELS.get(kind, 'клинические события'))} — {_e(count)}"
            for kind, count in sorted(event_counts.items())
        ) or "клинические события не извлечены"
        coverage = (timeline.get("coverage") or {}).get("completeness", "UNKNOWN")
        body.append(
            '<div class="notice"><b>Временная шкала клинических событий:</b> '
            f'в доступных записях отмечены {counts_label}. '
            'Даты сохраняют семантику исходных полей; регистрация состояния опухоли не считается подтверждением прогрессирования. '
            'PFI по этой шкале автоматически не рассчитывается.</div>'
        )
        body.append(_technical_note("Техническая сноска для проверки проекта", [
            ("Типы и число событий в выгрузке", "; ".join(
                f"{kind}: {count}" for kind, count in sorted(event_counts.items())
            )),
            ("Полнота временного охвата", coverage),
            ("Ограничения источников", "; ".join(
                timeline.get("coverage", {}).get("limitations", []) or []
            )),
        ]))
    inference = meta.get("inference_candidates") or {}
    candidates = inference.get("candidates") or []
    if candidates:
        candidate_rows = []
        candidate_labels = {
            "PFI_PROXY": "Оценка интервала по началу следующей схемы",
            "UNLINKED_RESPONSE": "Найденное, но не привязанное значение ответа",
            "PLATINUM_NOT_OBSERVED": "Платина не обнаружена в доступной выгрузке",
            "PRR_RSS_EPISODE_LINK": "Кандидат на связь события ПРР со схемой РСС",
        }
        for candidate in candidates:
            label = candidate_labels.get(candidate.get("candidate_type"), candidate.get("candidate_type", "Кандидат"))
            details = []
            if candidate.get("value_months") is not None:
                details.append(f"Ориентировочный интервал: {candidate.get('value_months')} мес.")
            if candidate.get("start_date") or candidate.get("end_date"):
                details.append(f"Период оценки: {candidate.get('start_date') or '—'} — {candidate.get('end_date') or '—'}")
            if candidate.get("event_date_candidate"):
                details.append(f"Дата записи: {candidate.get('event_date_candidate')}")
            details.append(CANDIDATE_STATUS_LABELS.get(
                str(candidate.get("status") or ""), "Статус требует уточнения"
            ))
            human_reason = CANDIDATE_REASON_LABELS.get(str(candidate.get("reason") or ""))
            if not human_reason:
                translated = [CANDIDATE_REASON_LABELS.get(str(item))
                              for item in (candidate.get("limitations") or [])]
                human_reason = " ".join(item for item in translated if item)
            if not human_reason:
                human_reason = "Кандидат требует проверки и не используется как подтверждённый клинический факт."
            technical = _technical_note("Техническая сноска для проверки проекта", [
                ("Исходный статус", candidate.get("status")),
                ("Исходный код причины", candidate.get("reason")),
                ("Исходные ограничения", "; ".join(candidate.get("limitations") or [])),
                ("Исходное значение", candidate.get("raw_value")),
            ])
            candidate_rows.append(
                '<li><b>' + _e(label) + '</b><br>' + _e('; '.join(details)) +
                '<p>' + _e(human_reason) + '</p>' + technical + '</li>'
            )
        body.append(
            '<div class="notice"><b>Предположения для экспертной проверки</b>'
            '<p>Оценка PFI до начала следующей схемы участвует в проверке по адаптированной политике и не считается подтверждённой датой прогрессирования. '
            'Остальные кандидаты приведены для просмотра и не используются при расчёте вердикта.</p>'
            '<ul>' + ''.join(candidate_rows) + '</ul></div>'
        )
    body.append('</section>')

    schemes = result.get("schemes_verdicts") or []
    body.append('<section class="section"><h2>Результаты по отдельным схемам</h2><p class="section-intro">Раскройте интересующую схему, чтобы увидеть период, состав назначения, объяснение результата и детализацию условий клинической рекомендации.</p>')
    if not schemes:
        body.append('<div class="empty">В доступных данных не обнаружено схем для детальной проверки.</div>')
    for scheme in schemes:
        idx = scheme.get("index", "—")
        start, end = scheme.get("start"), scheme.get("end")
        period = f'{_e(start)} — {_e(end)}' if start or end else "Даты не указаны"
        drugs = _e(scheme.get("mnn"))
        line = scheme.get("line")
        line_label = _e(line) if line else "Не определена"
        confidence = {"explicit": "определена явно", "ambiguous": "неоднозначная", "unknown": "не определена"}.get(scheme.get("line_confidence"), scheme.get("line_confidence"))
        grouping = scheme.get("grouping_evidence") or {}
        grouping_label = (f"{grouping.get('merged_visit_count')} виз. · окно {grouping.get('max_gap_days')} дн."
                          if grouping else "Не указано")
        maintenance = scheme.get("maintenance_evidence") or {}
        maintenance_value = maintenance.get("value")
        maintenance_label = ("Да" if maintenance_value is True else
                             "Нет" if maintenance_value is False else "Не установлено")
        maintenance_source = maintenance.get("source_field")
        maintenance_level = maintenance.get("evidence_level")
        maintenance_detail = " · ".join(str(x) for x in (maintenance_level, maintenance_source) if x)
        body.append(f'<details class="scheme"><summary><span><span class="scheme-title">Схема { _e(idx) }</span><span class="scheme-sub">{_e(period)} · {drugs}</span></span>{_status(scheme.get("verdict", ""))}</summary><div class="scheme-content">')
        body.append('<div class="scheme-meta">' +
                    f'<div class="meta-item"><b>Период назначения</b>{_e(period)}</div>' +
                    f'<div class="meta-item"><b>Препараты (МНН)</b>{drugs}</div>' +
                    f'<div class="meta-item"><b>Линия терапии</b>{line_label}</div>' +
                    f'<div class="meta-item"><b>Определение линии</b>{_e(confidence)}</div>' +
                    f'<div class="meta-item"><b>Число циклов</b>{_e(scheme.get("cycles_count"))}</div>' +
                    f'<div class="meta-item"><b>Основание группировки</b>{_e(grouping_label)}</div>' +
                    f'<div class="meta-item"><b>Поддерживающий режим</b>{_e(maintenance_label)}{(" — " + _e(maintenance_detail)) if maintenance_detail else ""}</div>' +
                    f'<div class="meta-item"><b>Оценка PFI для схемы</b>{_e(scheme.get("pfi_at_scheme"))}'
                    f'<small>{"Оценка по датам введений и следующей схемы" if scheme.get("pfi_at_scheme_basis") else ""}</small></div>' + '</div>')
        body.append(f'<div class="reason"><span class="reason-label">Клиническое обоснование результата</span>{_reason_content(scheme.get("reason"))}</div>')
        if scheme.get("missing_fields"):
            body.append(f'<div class="missing-box"><strong>Для оценки этой схемы не хватает сведений</strong><p>{_e(_human_fields(scheme.get("missing_fields")))}</p></div>')
        body.append('<h3>Детализация критериев</h3><p class="section-intro">Каждая строка показывает результат сопоставления с отдельным формализованным условием или противопоказанием.</p>')
        body.append(_scheme_checks(scheme.get("all_checks") or []))
        body.append('</div></details>')
    body.append('</section>')

    body.append('<section class="section"><h2>Методологические ограничения</h2><p>Результат зависит от полноты и качества исходных медицинских сведений, корректности их нормализации, правил сопоставления и формализации клинической рекомендации. Автоматическая система проверяет только реализованные в ней условия и не оценивает все аспекты клинической ситуации.</p><p>Отсутствие сведений не следует трактовать как отсутствие соответствующего клинического признака. Выявленное формальное несоответствие, как и результат «соответствует», требует интерпретации специалистом с учётом первичной документации и клинического контекста.</p></section>')
    body.append('</main>')
    target.write_text(_page(f"Индивидуальный отчёт {patient_id}", ''.join(body)), encoding="utf-8")
    return target


def _parse_scheme_summary(value):
    if not value:
        return []
    parsed = []
    for item in str(value).split("|"):
        if ":" in item:
            index, status = item.split(":", 1)
            parsed.append((index, status))
    return parsed


def write_batch_report(results: list[dict], target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    counts = Counter(r.get("verdict", "ERROR") for r in results)
    total = len(results)
    completed = sum(counts.get(k, 0) for k in ("COMPLIANT", "NON_COMPLIANT", "INSUFFICIENT_DATA", "PARTIALLY_ASSESSED", "NOT_APPLICABLE"))
    subtitle = f'Сводка результатов пакетной обработки · Записей в выборке: <b>{total}</b>'
    body = [_header("Сводный отчёт", subtitle, "ОБЗОР РЕЗУЛЬТАТОВ ПАКЕТНОЙ ПРОВЕРКИ"), '<main>']
    body.append('<section class="section"><h2>Сводные показатели</h2><p class="section-intro">Распределение записей по итоговым статусам обработки.</p><div class="metrics">')
    metrics = [
        ("COMPLIANT", "Соответствуют", "Формальное соответствие условиям КР"),
        ("NON_COMPLIANT", "Несоответствия", "Обнаружено формальное расхождение"),
        ("INSUFFICIENT_DATA", "Недостаточно данных", "Нужны дополнительные сведения"),
        ("PARTIALLY_ASSESSED", "Частично оценена", "Есть соответствующие схемы, но часть истории требует дополнительных сведений"),
        ("NOT_APPLICABLE", "Нет применимых условий", "Условия проверки не применимы"),
        ("NO_DATA", "Данные не найдены", "Запись не обнаружена в источнике"),
        ("ERROR", "Ошибки обработки", "Не удалось завершить обработку"),
    ]
    body.append(''.join(_metric(counts.get(k, 0), label, hint) for k, label, hint in metrics))
    body.append('</div>')
    distribution = [
        ("COMPLIANT", "#23845b", "Соответствуют"),
        ("NON_COMPLIANT", "#c65353", "Несоответствия"),
        ("INSUFFICIENT_DATA", "#d49a2a", "Недостаточно данных"),
        ("PARTIALLY_ASSESSED", "#b58a45", "Частично оценена"),
        ("NOT_APPLICABLE", "#8795a8", "Не применимо"),
        ("NO_DATA", "#aab5c2", "Нет данных"),
        ("ERROR", "#6e7785", "Ошибки"),
    ]
    if total:
        segments = ''.join(
            f'<span style="width:{counts.get(key, 0) / total * 100:.3f}%;background:{color}" title="{label}: {counts.get(key, 0)}"></span>'
            for key, color, label in distribution if counts.get(key, 0)
        )
        legend = ''.join(
            f'<span><i style="background:{color}"></i>{label}: {counts.get(key, 0)}</span>'
            for key, color, label in distribution if counts.get(key, 0)
        )
        body.append(f'<div class="distribution"><div class="distribution-title">Структура результатов обработки</div><div class="distribution-bar" role="img" aria-label="Распределение результатов: {escape(", ".join(f"{label} — {counts.get(key, 0)}" for key, _, label in distribution))}">{segments}</div><div class="distribution-legend">{legend}</div></div>')
    body.append('<div class="notice"><b>Обработано записей:</b> ' + str(completed) + ' из ' + str(total) + '. Статусы отражают результат автоматизированной обработки и проверки, а не клиническое заключение по пациенту.</div></section>')

    blocking_counter = Counter()
    applicability_counter = Counter()
    for row in results:
        blocking_counter.update(
            field.strip() for field in str(row.get("blocking_criteria", "")).split(";")
            if field.strip()
        )
        applicability_counter.update(
            field.strip() for field in str(row.get("unknown_applicability", "")).split(";")
            if field.strip()
        )
    if blocking_counter or applicability_counter:
        body.append('<section class="section"><h2>Причины неполноты оценки</h2>'
                    '<p class="section-intro">Показано, каких сведений не хватило для проверки правил или определения их применимости. Число указывает количество историй.</p>')
        for title, counter in (
            ("Недостающие сведения применимых правил", blocking_counter),
            ("Неизвестная применимость правил", applicability_counter),
        ):
            if counter:
                rows_html = ''.join(
                    f'<li><span class="rule-gap-label">{_e(_human_fields([field]))}</span>'
                    f'<span class="rule-gap-count" aria-label="{count} историй">{count}</span></li>'
                    for field, count in counter.most_common()
                )
                body.append(f'<h3>{_e(title)}</h3><ul class="rule-gap-list">{rows_html}</ul>')
        body.append('<details class="policy-help"><summary>Допущения и ограничения исходных данных</summary><div>'
                    '<p><b>PFI.</b> Когда дата прогрессирования не подтверждена, для некоторых правил используется отдельно помеченная оценка: от последнего зарегистрированного введения платины (при отсутствии даты — от даты схемы) до начала следующей схемы. Это приближение, а не подтверждённый PFI.</p>'
                    '<p><b>BRCA.</b> Общий маркер BRCA может учитываться только в правилах для BRCA1 и BRCA2 вместе. Он не считается результатом по одному конкретному гену.</p>'
                    '<p><b>Линия лечения.</b> Коды 1–4 трактуются как линии, а коды 5–8 — как этапы терапии. Если линию нельзя определить однозначно, применимость правила остаётся неизвестной.</p>'
                    '<p><b>Другие пропуски.</b> Не связанные с нужной схемой сведения об ответе, Grade, морфологии или эпизоде диагноза считаются недоступными для этой проверки. Пустое поле не означает, что клинический признак отсутствует.</p>'
                    '<p>Счётчики показывают, чего не хватило после применения этих правил обработки данных.</p>'
                    '</div></details>')
        body.append('</section>')

    body.append('<section class="section"><h2>Результаты по записям</h2><p class="section-intro">Для записей с доступными клиническими данными сформирован отдельный отчёт с подробной информацией и основаниями проверки.</p>')
    if not results:
        body.append('<div class="empty">В этом запуске нет записей для отображения.</div>')
    else:
        body.append('<div class="table-wrap"><table class="batch-table"><colgroup><col style="width:14%"><col style="width:12%"><col style="width:12%"><col style="width:12%"><col style="width:18%"><col style="width:24%"><col style="width:8%"></colgroup><thead><tr><th>Идентификатор</th><th>Диагноз</th><th>Вердикт истории</th><th>Последняя схема</th><th>Проверка схем</th><th>Комментарий системы</th><th>Подробности</th></tr></thead><tbody>')
        for row in results:
            pid = str(row.get("npolis", ""))
            verdict = row.get("verdict", "ERROR")
            has_patient_report = verdict not in {"NO_DATA", "ERROR"}
            rel = f'patients/patient_{escape(pid, quote=True)}_report.html'
            report_cell = f'<a href="{rel}">Открыть отчёт →</a>' if has_patient_report else '<span class="reference">Не сформирован</span>'
            schemes = _parse_scheme_summary(row.get("schemes_summary"))
            scheme_text = '<br>'.join(f'{escape(str(i))}: {_status(s)}' for i, s in schemes) if schemes else 'Нет сведений о схемах'
            body.append('<tr>' + f'<td><b>{_e(pid)}</b></td><td>{_e(_diagnosis_display(row.get("diagnosis")))}</td><td>{_status(row.get("history_verdict", verdict))}</td><td>{_status(row.get("last_scheme_verdict", "NOT_APPLICABLE"))}</td>' +
                        f'<td><div class="scheme-list">{scheme_text}</div></td><td>{_batch_reason_cell(row)}</td><td>{report_cell}</td></tr>')
        body.append('</tbody></table></div>')
    body.append('</section>')

    body.append('<section class="section"><h2>Пояснение статусов</h2><p class="section-intro">Используйте эти определения при чтении сводной таблицы. Для клинической интерпретации откройте индивидуальный отчёт.</p><div class="legend">')
    explanations = [
        ("COMPLIANT", "Нет выявленных расхождений среди условий, которые система смогла проверить."),
        ("NON_COMPLIANT", "Обнаружено расхождение с реализованным условием или противопоказанием."),
        ("INSUFFICIENT_DATA", "Для оценки одного или нескольких применимых условий не хватает данных."),
        ("PARTIALLY_ASSESSED", "Часть истории оценена, но это не означает соответствия всей истории: для остальных схем недостаточно клинических данных."),
        ("NOT_APPLICABLE", "В истории не обнаружены условия, к которым применимы реализованные правила."),
        ("NO_DATA", "По указанной записи не удалось получить данные из выбранного источника."),
        ("ERROR", "Обработка завершилась ошибкой; итоговый вердикт по записи не рассчитан."),
    ]
    for key, explanation in explanations:
        body.append(f'<div class="legend-item">{_status(key)}<p>{escape(explanation)}</p></div>')
    body.append('</div><div class="notice">Сводный отчёт предназначен для обзора результатов запуска и навигации. Он не заменяет индивидуальный анализ клинических сведений, проверку первичной документации и экспертную оценку.</div></section>')
    body.append('</main>')
    target.write_text(_page("Сводный отчёт пакетной обработки", ''.join(body)), encoding="utf-8")
    return target
