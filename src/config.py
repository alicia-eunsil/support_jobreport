"""Reviewed API mappings, separate from the survey evidence catalogue."""

import json
from pathlib import Path

from .models import DataError, Metric, Module, Source

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_MODULES = {
    "insurance_workers": "사용자 요청: API 연계 불가로 고용보험 피보험자 지표 제외",
    "insurance_workplaces": "사용자 요청: API 연계 불가로 고용보험 적용 사업장 지표 제외",
}
REGIONS = (
    "경기도", "가평군", "고양시", "과천시", "광명시", "광주시", "구리시", "군포시",
    "김포시", "남양주시", "동두천시", "부천시", "성남시", "수원시", "시흥시",
    "안산시", "안성시", "안양시", "양주시", "양평군", "여주시", "연천군", "오산시",
    "용인시", "의왕시", "의정부시", "이천시", "파주시", "평택시", "포천시", "하남시", "화성시",
)
COMPARISON_REGIONS = ("전국",) + REGIONS
TIME_LABELS = {"year_end": "연말(12월 말)", "annual": "원천 연간값", "half_1": "상반기", "half_2": "하반기"}
CALC_LABELS = {"value": "원자료", "yoy_delta": "전년 대비 증감", "yoy_rate": "전년 대비 증감률(%)", "yoy_pp": "전년 대비 변화(%p)", "share": "구성비(%)"}
SOURCES = {
    "resident": Source("resident", "101", "DT_1B040A3", "행정구역(시군구)별, 성별 인구수", "행정안전부 · KOSIS", "Y", "A", "objL1", "주민등록지", "주민등록인구(거주자·거주불명자·재외국민), 외국인 제외. 연간 공표값인 12월 말 인구 사용."),
    "employment": Source("employment", "101", "DT_1ES3A01S", "시군구 경제활동인구 총괄", "지역별고용조사 · KOSIS", "S", "A", "objL1", "거주지", "만 15세 이상 가구원 대상. 상반기(4월)·하반기(10월)를 별도 비교하며 연평균으로 환산하지 않음. 15~64세 고용률은 별도 지표."),
    "business": Source("business", "210", "DT_1K63001_FRM101", "산업소분류 및 시군별 사업체수 및 종사자수", "경기도 · KOSIS", "Y", "B", "objL2", "사업장 소재지", "2020년 이후 사업체조사 계열. 현재 표의 수록범위만 제공하며 구·신 표는 자동 연결하지 않음.", "제10차 한국표준산업분류(해당 표). 타 분류 표와 연결 안 함", "A", "objL1", ("0",) + tuple("ABCDEFGHIJKLMNOPQRS")),
}
POP = Metric("population", "T20", "주민등록인구", "명")
MEN = Metric("male_population", "T21", "남자 인구", "명")
WOMEN = Metric("female_population", "T22", "여자 인구", "명")
EMP_RATES = (
    Metric("participation_rate_15plus", "T6", "경제활동참가율(15세 이상)", "%", "rate", 1),
    Metric("employment_rate_15plus", "T7", "고용률(15세 이상)", "%", "rate", 1),
    Metric("employment_rate_15to64", "T11", "고용률(15~64세)", "%", "rate", 1),
    Metric("unemployment_rate", "T8", "실업률", "%", "rate", 1),
)
LABOR = (
    Metric("population_15plus", "T1", "15세 이상 인구", "천명", decimals=1),
    Metric("labor_force", "T2", "경제활동인구", "천명", decimals=1),
    Metric("employed", "T3", "취업자", "천명", decimals=1),
    Metric("unemployed", "T4", "실업자", "천명", decimals=1),
)
INACTIVE = Metric("inactive", "T5", "비경제활동인구", "천명", decimals=1)
BUSINESSES = Metric("establishments", "T001", "사업체 수", "개")
WORKERS = Metric("establishment_workers", "T002", "사업체 종사자 수", "명")
MODULES = {
    m.id: m for m in (
        Module("population_total", "전체 인구 규모·추이", "인구", "resident", (POP,), (1, 3, 4, 5, 6), 5, ("year_end",), "외국인은 포함되지 않습니다."),
        Module("population_sex", "성별 인구", "인구", "resident", (POP, MEN, WOMEN), (1, 2, 3, 4, 5, 6), 1, ("year_end",), "남·여 구성비의 분모는 같은 시점의 주민등록 총인구입니다."),
        Module("employment_key", "주요 고용지표", "고용", "employment", EMP_RATES, (2, 3, 4, 5), None, ("half_1", "half_2"), "기간 기본값은 조사상 3년·5년 동률이므로 직접 선택합니다. 도·전국 자료는 이 시군구 표에 없어 비교하지 않습니다."),
        Module("labor_force", "경제활동인구·취업자·실업자 총괄", "고용", "employment", LABOR, (2, 3, 5, 6), 5, ("half_1", "half_2"), "천명 단위 원천 공표값을 유지합니다."),
        Module("inactive_population", "비경제활동인구", "고용", "employment", (INACTIVE,), (1, 2, 3, 4, 5, 6), 5, ("half_1", "half_2"), "총괄을 제공합니다. 성·연령별 세분은 별도 표 검증 후 추가합니다."),
        Module("establishment_industry", "산업별 사업체 수", "산업", "business", (BUSINESSES,), (1, 2, 3, 4, 5), 2, ("annual",), "전산업과 산업대분류를 제공합니다. 원천의 가용기간이 짧으면 가능한 기간만 선택합니다."),
        Module("establishment_workers_industry", "산업별 사업체 종사자 수", "산업", "business", (WORKERS,), (1, 2, 3, 4, 5), 2, ("annual",), "사업장 소재지 기준이며 거주지 기준 취업자와 다릅니다."),
    )
}


def load_catalog(*, include_excluded: bool = False) -> list[dict]:
    catalog = json.loads((ROOT / "data/catalog.json").read_text(encoding="utf-8-sig"))["modules"]
    return catalog if include_excluded else [m for m in catalog if m["id"] not in EXCLUDED_MODULES]


def get_module(module_id: str) -> Module:
    if module_id in EXCLUDED_MODULES:
        raise DataError("API 연계가 불가능하여 제공 대상에서 제외한 통계입니다.", "not_enabled")
    module = MODULES.get(module_id)
    if module is None or not module.enabled:
        raise DataError("아직 원천 연결을 검증하지 않은 통계입니다.", "not_enabled")
    return module
