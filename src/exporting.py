from __future__ import annotations

import io
import json
import math
import re

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import Snapshot

RAW_LABELS = {"region": "지역", "metric_id": "지표ID", "metric": "지표", "category_id": "분류코드", "category": "분류", "year": "연도", "reference_period": "기준기간", "source_period": "원천기간코드", "unit": "단위", "value": "값", "status": "상태", "raw_value": "원문값", "yoy_delta": "전년 대비 증감", "yoy_rate": "전년 대비 증감률(%)", "yoy_pp": "전년 대비 변화(%p)", "share": "구성비(%)", "decimals": "표시 소수자리"}
RAW_LABELS.update({"original_unit": "응답 원문 단위", "unit_basis": "단위 확인 근거"})


def table_frame(snapshot: Snapshot) -> pd.DataFrame:
    periods = snapshot.resolved["reference_periods"]
    latest = periods[-1]
    grouped = {}
    calculations = snapshot.request["calculations"]
    for row in snapshot.rows:
        key = row["region"], row["metric_id"], row["category_id"]
        target = grouped.setdefault(key, {"지역": row["region"], "지표": row["metric"], "분류": row["category"], "단위": row["unit"], **{p: None for p in periods}})
        target[row["reference_period"]] = row["value"]
        if row["reference_period"] == latest:
            for code, label in [("yoy_delta", "전년 대비 증감"), ("yoy_rate", "전년 대비 증감률(%)"), ("yoy_pp", "전년 대비 변화(%p)"), ("share", "최신 구성비(%)")]:
                if code in calculations:
                    target[label] = row[code]
    return pd.DataFrame(grouped.values())


def display_frame(snapshot: Snapshot) -> pd.DataFrame:
    frame = table_frame(snapshot)
    frame = frame.astype({col: object for col in frame.columns[4:]})
    precision = {(r["region"], r["metric"], r["category"]): r["decimals"] for r in snapshot.rows}
    for index, row in frame.iterrows():
        decimals = precision[row["지역"], row["지표"], row["분류"]]
        for col in frame.columns[4:]:
            value = row[col]
            digits = 1 if "(%)" in col or "(%p)" in col else decimals
            frame.loc[index, col] = "—" if pd.isna(value) else f"{value:,.{digits}f}"
    return frame


def safe_text(value: object) -> object:
    if not isinstance(value, str):
        return value
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value)
    if value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def unique_sheet_name(label: str, used: set[str]) -> str:
    base = re.sub(r"[\\/*?:\[\]]", "_", label).strip("'")[:31] or "통계"
    name = base
    counter = 2
    while name.casefold() in used:
        suffix = f"_{counter}"
        name = base[:31 - len(suffix)] + suffix
        counter += 1
    used.add(name.casefold())
    return name


def _append(ws, values):
    ws.append([safe_text(v) if not (isinstance(v, float) and math.isnan(v)) else None for v in values])


def _style(ws):
    ws.freeze_panes = "E2"
    ws.auto_filter.ref = ws.dimensions
    for cell in ws[1]:
        cell.fill = PatternFill("solid", fgColor="136F63")
        cell.font = Font(color="FFFFFF", bold=True)
    for col in ws.columns:
        width = min(65, max(14, max((len(str(c.value or "")) for c in col), default=10) + 2))
        ws.column_dimensions[get_column_letter(col[0].column)].width = width
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if isinstance(cell.value, (int, float)):
                cell.number_format = "#,##0.##########"


def export_excel(snapshots: list[Snapshot]) -> bytes:
    if not snapshots or any(s.status not in {"ok", "partial"} for s in snapshots):
        raise ValueError("내보낼 유효한 조회 결과가 없습니다.")
    book = Workbook()
    book.remove(book.active)
    used = set()
    presentation_sheets = []
    manifest = book.create_sheet(unique_sheet_name("조회조건·출처", used))
    _append(manifest, ["모듈", "항목", "내용"])
    for snapshot in snapshots:
        fields = {"조회조건": snapshot.request, "적용조건": snapshot.resolved, "출처": snapshot.source, "결과ID": snapshot.result_id, "결과 생성시각": snapshot.generated_at, "데이터 버전": snapshot.data_version, "계산 규칙": snapshot.rule_version, "주석": snapshot.warnings}
        for key, value in fields.items():
            _append(manifest, [snapshot.label, key, json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value])
        sheet = book.create_sheet(unique_sheet_name(snapshot.label, used))
        frame = table_frame(snapshot)
        presentation_sheets.append((sheet, snapshot, frame))
        _append(sheet, list(frame.columns))
        for row in frame.itertuples(index=False, name=None):
            _append(sheet, row)
        raw_sheet = book.create_sheet(unique_sheet_name(snapshot.label + "_원자료", used))
        fields = list(RAW_LABELS)
        _append(raw_sheet, [RAW_LABELS[f] for f in fields])
        for row in snapshot.rows:
            _append(raw_sheet, [row.get(f) for f in fields])
    for sheet in book:
        _style(sheet)
    for sheet, snapshot, frame in presentation_sheets:
        precision = {(r["region"], r["metric"], r["category"]): r["decimals"] for r in snapshot.rows}
        for row_index, row in enumerate(frame.to_dict("records"), 2):
            digits = precision[row["지역"], row["지표"], row["분류"]]
            for col_index, label in enumerate(frame.columns[4:], 5):
                places = 1 if "(%)" in label or "(%p)" in label else digits
                sheet.cell(row_index, col_index).number_format = "#,##0" + ("." + "0" * places if places else "")
    result = io.BytesIO()
    book.save(result)
    return result.getvalue()
