import json
from pathlib import Path

from src.models import Query, now_seoul

FIXTURE = json.loads((Path(__file__).parent / "fixtures/synthetic.json").read_text(encoding="utf-8"))
POP_ITEMS = [{"OBJ_ID": "ITEM", "ITM_ID": code, "ITM_NM": label} for code, label in [("T20", "총인구수"), ("T21", "남자인구수"), ("T22", "여자인구수")]] + [{"OBJ_ID": "A", "ITM_ID": code, "ITM_NM": name} for code, name in [("41110", "수원시"), ("41820", "가평군"), ("41", "경기도"), ("00", "전국")]]
POP_PERIODS = [{"PRD_SE": "년", "STRT_PRD_DE": "2020", "END_PRD_DE": "2025"}]
EMP_ITEMS = [{"OBJ_ID": "ITEM", "ITM_ID": code, "ITM_NM": label} for code, label in [("T6", "경제활동참가율 (％)"), ("T7", "고용률 (%)"), ("T8", "실업률 (％)"), ("T11", "15~64세 고용률 (%)")]] + [{"OBJ_ID": "A", "ITM_ID": "3101", "ITM_NM": "수원시"}]
EMP_PERIODS = [{"PRD_SE": "반기", "STRT_PRD_DE": "2023 1/2", "END_PRD_DE": "2024 2/2"}]
BUS_ITEMS = [{"OBJ_ID": "ITEM", "ITM_ID": "T001", "ITM_NM": "사업체수"}, *[{"OBJ_ID": "A", "ITM_ID": code, "ITM_NM": name} for code, name in [("0", "전산업"), ("A", "농업"), ("C", "제조업")]], {"OBJ_ID": "B", "ITM_ID": "001", "ITM_NM": "수원시"}]
BUS_PERIODS = [{"PRD_SE": "년", "STRT_PRD_DE": "2020", "END_PRD_DE": "2023"}]


def raw_row(table, period, item, value, *, region="41110", unit="명", org="101", cycle="A", item_name="총인구수", category=None):
    row = {"ORG_ID": org, "TBL_ID": table, "C1": region, "ITM_ID": item, "ITM_NM": item_name, "PRD_DE": str(period), "PRD_SE": cycle, "DT": str(value), "UNIT_NM": unit, "LST_CHN_DE": "20261201"}
    if category is not None:
        row.update(C1=category, C2=region)
    return row


def population_rows(region="41110"):
    return [raw_row("DT_1B040A3", year, "T20", value, region=region) for year, value in FIXTURE["population"]]


def query(module="population_total", **overrides):
    defaults = dict(module_id=module, region="수원시", end_year=2025, year_count=5, time_policy="year_end", as_of_date=now_seoul().date().isoformat())
    defaults.update(overrides)
    return Query(**defaults)


def fetch(rows):
    return lambda source, params: (rows, now_seoul().isoformat())
