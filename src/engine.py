from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import asdict
from decimal import Decimal, InvalidOperation
from itertools import product
from uuid import uuid4

from .config import COMPARISON_REGIONS, REGIONS, SOURCES, get_module
from .kosis import annual_bounds, dimensions, resolve_region
from .models import DataError, Query, Snapshot, now_seoul


def parse_value(raw: object) -> tuple[float | None, str]:
    text = "" if raw is None else str(raw).strip()
    symbols = {"": "not_collected", "-": "not_applicable", "…": "not_collected", "...": "not_collected", "*": "suppressed", "X": "suppressed", "x": "suppressed", "p": "not_published"}
    if text in symbols:
        return None, symbols[text]
    try:
        value = float(Decimal(text.replace(",", "")))
    except (InvalidOperation, ValueError):
        raise DataError("원천 수치에 해석할 수 없는 통계부호가 있습니다. 운영자의 확인이 필요합니다.") from None
    if not math.isfinite(value):
        raise DataError("원천 수치에 유효하지 않은 숫자가 있습니다.")
    return value, "available"


def changes(current: float | None, previous: float | None, kind: str) -> dict:
    if current is None or previous is None:
        return {"yoy_delta": None, "yoy_rate": None, "yoy_pp": None}
    delta = float(Decimal(str(current)) - Decimal(str(previous)))
    return {
        "yoy_delta": delta if kind == "count" else None,
        "yoy_rate": delta / previous * 100 if kind == "count" and previous != 0 else None,
        "yoy_pp": delta if kind == "rate" else None,
    }


def cagr(first: float | None, last: float | None, elapsed_years: int) -> float | None:
    """Percent; elapsed years, not the number of observations. Not an enabled UI calculation."""
    if first is None or last is None or first <= 0 or last <= 0 or elapsed_years <= 0:
        return None
    return ((last / first) ** (1 / elapsed_years) - 1) * 100


def period_label(year: int, policy: str) -> str:
    return f"{year}-12" if policy == "year_end" else f"{year}-H{policy[-1]}" if policy.startswith("half_") else str(year)


def available_options(module_id: str, region: str, policy: str, metadata: list[dict], periods: list[dict]) -> dict:
    module = get_module(module_id)
    if region not in REGIONS or policy not in module.time_policies:
        raise DataError("지원하지 않는 지역 또는 기준시점입니다.", "invalid_condition")
    source = SOURCES[module.source_id]
    resolve_region(source, metadata, region)
    first, last = annual_bounds(source, periods, policy)
    comparisons = []
    for name in COMPARISON_REGIONS:
        if name == region:
            continue
        try:
            resolve_region(source, metadata, name)
        except DataError:
            continue
        comparisons.append(name)
    return {"first_year": first, "last_year": last, "end_years": list(range(last, first - 1, -1)), "year_counts": [n for n in module.allowed_year_counts if n <= last - first + 1], "compare_regions": comparisons}


def validate_query(query: Query, metadata: list[dict], periods: list[dict]) -> tuple:
    module = get_module(query.module_id)
    source = SOURCES[module.source_id]
    if query.as_of_date != now_seoul().date().isoformat():
        raise DataError("과거 공표본을 보관하지 않아 과거 작성기준일을 재현할 수 없습니다. 오늘 기준으로 조회해 주세요.", "invalid_condition")
    options = available_options(module.id, query.region, query.time_policy, metadata, periods)
    if type(query.end_year) is not int or query.end_year not in options["end_years"]:
        raise DataError("원천에 수록된 종료연도를 선택해 주세요.", "invalid_condition")
    if type(query.year_count) is not int or query.year_count not in options["year_counts"] or query.end_year - query.year_count + 1 < options["first_year"]:
        raise DataError("선택한 기간의 자료가 부족합니다. 제공 가능한 기간으로 변경해 주세요.", "invalid_condition")
    if len(query.compare_regions) > 3 or len(set(query.compare_regions)) != len(query.compare_regions) or any(r not in options["compare_regions"] for r in query.compare_regions):
        raise DataError("같은 통계표에서 제공하는 비교지역을 최대 3개 선택해 주세요.", "invalid_condition")
    calculations = {"value", "yoy_pp"} if all(m.kind == "rate" for m in module.metrics) else {"value", "yoy_delta", "yoy_rate"}
    if module.id in {"population_sex", "establishment_industry", "establishment_workers_industry"}:
        calculations.add("share")
    if "value" not in query.calculations or set(query.calculations) - calculations:
        raise DataError("이 통계에서 지원하지 않는 산출항목입니다.", "invalid_condition")
    groups = dimensions(metadata)
    expected_axes = {"ITEM", source.region_axis} | ({source.category_axis} if source.category_axis else set())
    if set(groups) != expected_axes:
        raise DataError("원천 분류 구조가 변경되어 통계표 매핑을 재검토해야 합니다.", "not_enabled")
    item_codes = {str(row["ITM_ID"]) for row in groups["ITEM"]}
    if any(m.item_code not in item_codes for m in module.metrics):
        raise DataError("원천 통계항목이 변경되어 매핑 확인이 필요합니다.", "not_enabled")
    return module, source, options


def make_snapshot(query: Query, metadata: list[dict], periods: list[dict], fetch_data) -> Snapshot:
    module, source, options = validate_query(query, metadata, periods)
    region_names = (query.region,) + query.compare_regions
    region_codes = {resolve_region(source, metadata, name): name for name in region_names}
    metric_by_code = {m.item_code: m for m in module.metrics}
    first_year = query.end_year - query.year_count + 1
    fetch_first = max(first_year - 1, options["first_year"])
    groups = dimensions(metadata)
    category_labels = {"total": "전체"}
    params = {source.region_param: "+".join(region_codes), "itmId": "+".join(metric_by_code)}
    if source.category_axis:
        category_labels = {str(r["ITM_ID"]): str(r["ITM_NM"]) for r in groups[source.category_axis] if str(r["ITM_ID"]) in source.category_codes}
        if "0" not in category_labels:
            raise DataError("원천의 전산업 분모 항목을 확인할 수 없습니다.", "not_enabled")
        params[source.category_param] = "+".join(category_labels)
    params["startPrdDe"] = f"{fetch_first}01" if source.period_code == "S" else str(fetch_first)
    params["endPrdDe"] = f"{query.end_year}02" if source.period_code == "S" else str(query.end_year)
    raw_rows, fetched_at = fetch_data(source, params)
    region_field = "C" + source.region_param[-1]
    category_field = "C" + source.category_param[-1] if source.category_param else None
    observations = {}
    updates = set()
    unit_from_item_label = False
    item_metadata = {str(r["ITM_ID"]): r for r in groups["ITEM"]}
    for raw in raw_rows:
        if str(raw.get("TBL_ID")) != source.table_id or str(raw.get("ORG_ID")) != source.org_id:
            raise DataError("요청과 다른 원천 통계표가 반환되었습니다.")
        region_code, item_code = str(raw.get(region_field, "")), str(raw.get("ITM_ID", ""))
        category_code = str(raw.get(category_field, "")) if category_field else "total"
        if region_code not in region_codes or item_code not in metric_by_code or category_code not in category_labels:
            raise DataError("요청과 다른 지역·분류·통계항목이 반환되었습니다.")
        raw_period = str(raw.get("PRD_DE", ""))
        if not re.fullmatch(r"\d{6}" if source.period_code == "S" else r"\d{4}", raw_period):
            raise DataError("원천 기준기간 형식을 확인할 수 없습니다.")
        if raw.get("PRD_SE") not in ({"S"} if source.period_code == "S" else {"Y", "A"}):
            raise DataError("원천의 통계 주기가 요청과 다릅니다.")
        if source.period_code == "S" and raw_period[-2:] != f"0{query.time_policy[-1]}":
            continue
        year = int(raw_period[:4])
        if not fetch_first <= year <= query.end_year:
            raise DataError("요청 범위 밖의 기준기간이 반환되었습니다.")
        metric = metric_by_code[item_code]
        original_unit = str(raw.get("UNIT_NM", "")).strip()
        unit = original_unit.replace("％", "%")
        unit_basis = "응답 단위"
        if not unit:
            # Some KOSIS tables put the unit in each item name rather than UNIT_NM.
            # Require both metadata and observation labels to agree; never infer from magnitude.
            def label_unit(label):
                match = re.search(r"\((천명|명|개|%)\)\s*$", str(label).replace("％", "%"))
                return match.group(1) if match else None
            meta_unit = label_unit(item_metadata[item_code].get("ITM_NM", ""))
            observed_unit = label_unit(raw.get("ITM_NM", ""))
            if meta_unit and meta_unit == observed_unit:
                unit, unit_basis, unit_from_item_label = meta_unit, "원천 항목명에 명시된 단위", True
        if unit != metric.unit:
            raise DataError("원천 단위가 설정과 달라 조회를 중단했습니다. 단위 매핑 확인이 필요합니다.", "not_enabled")
        value, status = parse_value(raw.get("DT"))
        if metric.kind == "rate" and value is not None and not 0 <= value <= 100:
            raise DataError("비율의 단위 범위(0~100)를 확인할 수 없습니다.")
        key = (region_codes[region_code], metric.id, category_code, year)
        if key in observations:
            raise DataError("중복된 관측값이 있어 합산하지 않고 조회를 중단했습니다.")
        observations[key] = {"value": value, "status": status, "raw_value": str(raw.get("DT", "")), "source_period": raw_period, "original_unit": original_unit, "unit_basis": unit_basis}
        if raw.get("LST_CHN_DE"):
            updates.add(str(raw["LST_CHN_DE"]))
    years = list(range(first_year, query.end_year + 1))
    if query.compare_regions:
        for region, year in product(region_names, years):
            if not any(k[0] == region and k[3] == year for k in observations):
                raise DataError(f"{region}의 {year}년 동일 기준 자료가 없습니다. 비교지역 또는 기간을 변경해 주세요.", "invalid_condition")
    rows = []
    missing = 0
    for region, metric, (category_code, category_label), year in product(region_names, module.metrics, category_labels.items(), years):
        observation = observations.get((region, metric.id, category_code, year), {"value": None, "status": "not_collected", "raw_value": "", "source_period": ""})
        previous = observations.get((region, metric.id, category_code, year - 1), {}).get("value")
        value = observation["value"]
        missing += value is None
        denominator_id = "population" if module.id == "population_sex" else metric.id
        denominator_category = "0" if source.category_axis else "total"
        denominator = observations.get((region, denominator_id, denominator_category, year), {}).get("value")
        share = value / denominator * 100 if "share" in query.calculations and value is not None and denominator is not None and denominator > 0 else None
        rows.append({"region": region, "metric_id": metric.id, "metric": metric.label, "category_id": category_code, "category": category_label, "year": year, "reference_period": period_label(year, query.time_policy), "unit": metric.unit, "decimals": metric.decimals, **observation, **changes(value, previous, metric.kind), "share": share})
    warnings = [module.note, source.definition]
    if unit_from_item_label:
        warnings.append("원천 응답의 단위 필드가 비어 있는 항목은 설명자료와 실제 항목명에 함께 명시된 단위(천명·%)를 대조하여 적용했습니다.")
    if fetch_first < first_year and set(query.calculations) & {"yoy_delta", "yoy_rate", "yoy_pp"}:
        warnings.append(f"첫 표시연도의 전년 대비 계산을 위해 표 밖의 {fetch_first}년 동일 기준 자료를 추가 조회했습니다.")
    if missing:
        warnings.append(f"미확보·비공표·해당 없음 등 수치가 없는 관측값 {missing}개는 0으로 대체하지 않았습니다. 상세 상태는 원자료 시트에서 확인할 수 있습니다.")
    warnings.append("공표일 이력을 보관하지 않습니다. 최종수정일은 공표일과 다르며 과거 작성 당시 값의 재현을 보장하지 않습니다.")
    available = sum(row["value"] is not None for row in rows)
    data_version = hashlib.sha256(json.dumps(raw_rows, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]
    return Snapshot(module.id, module.label, "no_data" if not available else "partial" if missing else "ok", asdict(query), {"reference_periods": [period_label(y, query.time_policy) for y in years], "region_codes": region_codes, "time_policy": query.time_policy, "units": sorted({m.unit for m in module.metrics}), "comparison_basis": "동일 통계표·동일 정의·동일 시점", "share_denominator": "같은 지역·같은 기간의 총인구" if module.id == "population_sex" else "같은 지역·같은 기간의 전산업·동일 지표"}, rows, {"institution": source.institution, "table_name": source.label, "table_id": source.table_id, "org_id": source.org_id, "url": source.url, "geography": source.geography, "classification": source.classification, "fetched_at": fetched_at, "last_changed_dates": sorted(updates), "published_at": None}, warnings, now_seoul().isoformat(timespec="seconds"), uuid4().hex, data_version, signature=query.signature)
