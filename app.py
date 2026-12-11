from __future__ import annotations

import hashlib
import hmac
import json

import streamlit as st
import pandas as pd

from src.config import CALC_LABELS, MODULES, REGIONS, SOURCES, TIME_LABELS, get_module, load_catalog
from src.engine import available_options, make_snapshot
from src.exporting import display_frame, export_excel
from src.models import DataError, Query, now_seoul
from src.runtime import access_password, api_key, data, metadata

st.set_page_config(page_title="일자리정책 데이터 빌더", page_icon="📊", layout="wide", initial_sidebar_state="collapsed")
st.markdown("""<style>
.block-container{padding-top:3rem;max-width:1000px}h1{letter-spacing:-1.4px}h2,h3{letter-spacing:-.6px}
[data-testid="stSidebar"]{border-right:1px solid #e5ebed}
</style>""", unsafe_allow_html=True)


@st.cache_data(max_entries=16, show_spinner=False)
def excel_bytes(snapshots_json: str):
    from src.models import Snapshot
    return export_excel([Snapshot(**s) for s in json.loads(snapshots_json)])


def reset_selection():
    st.session_state["module_selection"] = []
    for module_id in MODULES:
        st.session_state.pop(f"pick_{module_id}", None)
    st.session_state["snapshots"] = {}
    st.session_state["failures"] = {}


def toggle_module(module_id):
    selected = st.session_state["module_selection"]
    if st.session_state[f"pick_{module_id}"]:
        if module_id not in selected:
            selected.append(module_id)
    elif module_id in selected:
        selected.remove(module_id)


def move_module(module_id, direction):
    selected = list(st.session_state["module_selection"])
    index = selected.index(module_id)
    target = index + direction
    if 0 <= target < len(selected):
        selected[index], selected[target] = selected[target], selected[index]
        st.session_state["module_selection"] = selected


def execute_query(query, key):
    module_id = query.module_id
    try:
        with st.spinner(f"{MODULES[module_id].label} 조회 중…"):
            items, periods = metadata(key, MODULES[module_id].source_id)
            snapshot = make_snapshot(query, items, periods, lambda source, params: data(key, source.id, params))
            st.session_state.snapshots[module_id] = snapshot
            st.session_state.failures.pop(module_id, None)
    except DataError as exc:
        st.session_state.failures[module_id] = str(exc)
        st.session_state.snapshots.pop(module_id, None)
    except Exception:
        st.session_state.failures[module_id] = "자료 처리 중 오류가 발생했습니다. 잠시 후 재시도해 주세요."
        st.session_state.snapshots.pop(module_id, None)


def render_result(snapshot, query):
    with st.container(border=True):
        st.subheader(snapshot.label)
        if query is None or snapshot.signature != query.signature:
            st.warning("조회 조건이 변경되었습니다. 자료를 다시 조회하면 Excel을 받을 수 있습니다.")
            return False
        if snapshot.status == "no_data":
            st.info("선택한 조건의 자료를 확보하지 못했습니다. 지역 또는 기간을 변경해 주세요.")
            return False
        st.caption(" · ".join(snapshot.resolved["reference_periods"]) + " | 단위: " + ", ".join(snapshot.resolved["units"]))
        table_tab, chart_tab = st.tabs(["통계표", "그래프"])
        with table_tab:
            st.table(display_frame(snapshot))
        with chart_tab:
            for unit in snapshot.resolved["units"]:
                rows = pd.DataFrame([r for r in snapshot.rows if r["unit"] == unit])
                if (rows["category_id"] != "total").any():
                    latest = snapshot.resolved["reference_periods"][-1]
                    selected = rows[(rows["reference_period"] == latest) &
                                    (rows["region"] == snapshot.request["region"]) &
                                    (rows["category_id"] != "0")]
                    st.vega_lite_chart(selected, {
                        "mark": "bar",
                        "height": {"step": 22},
                        "encoding": {
                            "x": {"field": "value", "type": "quantitative", "title": unit},
                            "y": {"field": "category", "type": "nominal", "sort": None, "title": "산업"},
                        },
                    }, use_container_width=True)
                else:
                    rows["계열"] = rows["region"] + " · " + rows["metric"]
                    st.vega_lite_chart(rows, {
                        "mark": {"type": "line", "point": True},
                        "encoding": {
                            "x": {"field": "reference_period", "type": "ordinal", "title": "기준기간"},
                            "y": {"field": "value", "type": "quantitative", "title": unit},
                            "color": {"field": "계열", "type": "nominal"},
                        },
                    }, use_container_width=True)
            if any(row["category_id"] != "total" for row in snapshot.rows):
                st.caption("산업별 그래프는 기준지역의 최신 선택연도를 표시합니다. 전체 기간과 비교지역 수치는 통계표에서 확인할 수 있습니다.")
        content = excel_bytes(json.dumps([snapshot.to_dict()], ensure_ascii=False, sort_keys=True))
        st.download_button("Excel 받기", content, f"{snapshot.request['region']}_{snapshot.module_id}.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key=f"xlsx_{snapshot.module_id}")
        source = snapshot.source
        st.markdown(f"출처: {source['institution']} · [{source['table_name']}]({source['url']})")
        st.caption(f"원천 조회: {source['fetched_at']} · 최종수정일: {', '.join(source['last_changed_dates']) or '미확인'} · 공표일: 미확인")
        with st.expander("통계 정의·주석·조회조건"):
            for warning in snapshot.warnings:
                st.write("• " + warning)
            st.json({"조회조건": snapshot.request, "적용조건": snapshot.resolved, "결과ID": snapshot.result_id, "데이터 버전": snapshot.data_version})
        return True


def check_password():
    entered = st.session_state.pop("password_input", "")
    password = access_password()
    if password and hmac.compare_digest(entered.encode(), password.encode()):
        st.session_state["authenticated_digest"] = hashlib.sha256(password.encode()).digest()
        st.session_state.pop("login_failed", None)
    else:
        st.session_state["login_failed"] = True


def period_query(module, region, key, loading_area):
    policy = module.time_policies[0]
    if len(module.time_policies) > 1:
        policy = st.radio("조회할 반기", module.time_policies, index=None, horizontal=True,
                          format_func=TIME_LABELS.get, key=f"policy_{module.id}")
        if policy is None:
            st.caption("상반기 또는 하반기를 선택하면 조회 가능한 연도가 표시됩니다.")
            return None
    try:
        with loading_area, st.spinner(f"{module.label} 조회 조건을 불러오는 중입니다…"):
            items, periods = metadata(key, module.source_id)
            options = available_options(module.id, region, policy, items, periods)
    except DataError as exc:
        st.warning(str(exc))
        return None

    year_col, count_col = st.columns(2)
    end_year = year_col.selectbox("마지막 연도", options["end_years"], key=f"end_{module.id}_{region}_{policy}")
    counts = [n for n in options["year_counts"] if n <= end_year - options["first_year"] + 1]
    if not counts:
        st.info("이 연도로 끝나는 조회 기간이 없습니다. 마지막 연도를 변경해 주세요.")
        return None
    default = module.default_year_count
    count = count_col.selectbox("조회할 기간", counts, index=counts.index(default) if default in counts else None,
                                format_func=lambda n: f"{n}년", placeholder="기간을 선택하세요",
                                key=f"count_{module.id}_{region}_{policy}_{end_year}")
    if count is None:
        st.caption("조회할 기간을 선택해 주세요.")
        return None
    first_year = end_year - count + 1
    span = f"{end_year}년" if count == 1 else f"{first_year}~{end_year}년"
    st.caption(f"{region} · {span} · {TIME_LABELS[policy]}")
    with st.expander("비교지역·추가 산출항목 변경"):
        comparisons = st.multiselect("비교지역 (최대 3개)", options["compare_regions"], max_selections=3,
                                     key=f"compare_{module.id}_{region}_{policy}")
        extras = ["yoy_pp"] if all(m.kind == "rate" for m in module.metrics) else ["yoy_delta", "yoy_rate"]
        if module.id in {"population_sex", "establishment_industry", "establishment_workers_industry"}:
            extras.append("share")
        calculations = st.multiselect("원자료와 함께 볼 항목", extras, default=extras,
                                      format_func=CALC_LABELS.get, key=f"extra_calc_{module.id}")
        st.caption(module.note)
        st.caption(f"원천 수록범위 {options['first_year']}~{options['last_year']}년 · {SOURCES[module.source_id].institution}")
    return Query(module.id, region, end_year, count, policy, tuple(comparisons),
                 ("value", *calculations), now_seoul().date().isoformat())


def main():
    password = access_password()
    authenticated = bool(password) and st.session_state.get("authenticated_digest") == hashlib.sha256(password.encode()).digest()
    st.title("일자리정책 데이터 빌더" if authenticated else "일자리공시제 데이터 빌더")
    if not password:
        st.session_state.clear()
        st.info("접속 비밀번호 설정을 기다리고 있습니다. 관리자에게 문의해 주세요.")
        return
    if not authenticated:
        st.session_state.pop("authenticated_digest", None)
        with st.form("login", clear_on_submit=True):
            st.text_input("접속 비밀번호", type="password", key="password_input")
            st.form_submit_button("접속", on_click=check_password)
        if st.session_state.get("login_failed"):
            st.error("비밀번호가 일치하지 않습니다.")
        return
    key = api_key()
    st.session_state.setdefault("snapshots", {})
    st.session_state.setdefault("failures", {})
    available = {mid: module for mid, module in MODULES.items() if module.enabled}
    with st.sidebar:
        st.button("로그아웃", on_click=st.session_state.clear)
        st.subheader("작성 정보")
        st.date_input("작성기준일", now_seoul().date(), disabled=True)
        st.caption("현재 공표된 자료를 조회합니다. 과거 공표본 재현은 제공하지 않습니다.")
        st.button("선택 초기화", on_click=reset_selection, use_container_width=True)
        st.divider()
        st.write("자료 활용 안내")
        st.caption("통계별 최신 기준기간이 다릅니다. 조회 결과의 단위·시점·출처를 확인하고 활용하세요.")
        with st.expander("전체 통계 제공 현황"):
            for item in load_catalog():
                status = "조회 가능" if item["id"] in available else "원천 검토 중"
                st.caption(f"{item['category']} · {item['name']} · {status} · 활용 확인 {item['evidence']['confirmed_city_count']}/30개 시군")
    if not key:
        st.warning("KOSIS 인증키가 설정되지 않아 조회할 수 없습니다. 관리자는 Streamlit 앱 설정의 Secrets에 KOSIS_API_KEY를 등록해 주세요.")
    with st.container(border=True):
        st.subheader("지역과 통계 선택")
        region = st.selectbox("기준지역", REGIONS, index=None, key="region",
                              format_func=lambda name: "경기도 전체" if name == "경기도" else name,
                              placeholder="경기도 전체 또는 시군을 선택하세요")
        categories = list(dict.fromkeys(module.category for module in available.values()))
        category = st.radio("분야", categories, horizontal=True, key="stat_category")
        selected = st.session_state.setdefault("module_selection", [])
        st.markdown(f"**{category} 분야에서 조회할 통계**")
        for mid, module in available.items():
            if module.category == category:
                widget_key = f"pick_{mid}"
                st.session_state.setdefault(widget_key, mid in selected)
                st.checkbox(module.label, key=widget_key, on_change=toggle_module, args=(mid,))
        other_fields = [MODULES[mid].label for mid in selected if MODULES[mid].category != category]
        if other_fields:
            st.caption("다른 분야에서 선택한 통계 · " + ", ".join(other_fields))
        else:
            st.caption("다른 분야의 통계도 함께 선택할 수 있습니다.")
    if not region or not selected:
        st.caption("기준지역을 선택해 주세요." if not region else "조회할 통계를 하나 이상 체크해 주세요.")
        return
    if not key:
        return

    loading_area = st.container()
    st.subheader("조회 기간")
    queries = {}
    for position, module_id in enumerate(selected):
        module = get_module(module_id)
        with st.container(border=True):
            if len(selected) > 1:
                heading, up, down = st.columns([6, 1, 1])
                heading.markdown(f"**{module.label}**")
                up.button("↑", key=f"up_{module_id}", help="조회 순서 앞으로", disabled=position == 0,
                          on_click=move_module, args=(module_id, -1))
                down.button("↓", key=f"down_{module_id}", help="조회 순서 뒤로", disabled=position == len(selected) - 1,
                            on_click=move_module, args=(module_id, 1))
            else:
                st.markdown(f"**{module.label}**")
            query = period_query(module, region, key, loading_area)
            if query is not None:
                queries[module_id] = query
                if len(selected) > 1 and st.button("이 통계만 조회", key=f"query_{module_id}"):
                    execute_query(query, key)
    pending = [MODULES[mid].label for mid in selected if mid not in queries]
    if pending:
        st.caption("조회 조건을 확인할 통계 · " + ", ".join(pending))
    if st.button("선택한 자료 조회", type="primary", use_container_width=True, disabled=bool(pending)):
        for module_id in selected:
            execute_query(queries[module_id], key)
    if not any(mid in st.session_state.snapshots or mid in st.session_state.failures for mid in selected):
        return
    st.divider()
    st.subheader("조회 결과")
    valid = []
    for module_id in selected:
        if module_id in st.session_state.failures:
            st.error(f"{MODULES[module_id].label}: {st.session_state.failures[module_id]}")
        snapshot = st.session_state.snapshots.get(module_id)
        if snapshot is not None and render_result(snapshot, queries.get(module_id)):
            valid.append(snapshot)
    if len(valid) > 1:
        content = excel_bytes(json.dumps([s.to_dict() for s in valid], ensure_ascii=False, sort_keys=True))
        st.download_button(f"현재 조건과 일치하는 {len(valid)}개 통계 전체 Excel 받기", content, f"{region}_일자리대책_지역현황.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary")


if __name__ == "__main__":
    main()
