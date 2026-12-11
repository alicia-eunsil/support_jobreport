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
.block-container{padding-top:2rem;max-width:1450px}h1{letter-spacing:-1.4px}h2,h3{letter-spacing:-.6px}
[data-testid="stSidebar"]{border-right:1px solid #e5ebed}
.eyebrow{font-size:12px;letter-spacing:1.5px;color:#136f63;font-weight:700}
.intro{color:#516472;line-height:1.8;margin-bottom:1.5rem}
.welcome{background:#f4f7f8;border-radius:12px;padding:24px;line-height:1.9;border:1px solid #e5ebed}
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


def main():
    st.markdown('<div class="eyebrow">LOCAL EMPLOYMENT · DATA BUILDER</div>', unsafe_allow_html=True)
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
    catalog = load_catalog()
    key = api_key()
    st.session_state.setdefault("snapshots", {})
    st.session_state.setdefault("failures", {})
    st.markdown('<div class="intro">일자리대책에 필요한 지역현황 자료를 한곳에서.<br>지역과 통계를 선택하고, 결과를 Excel로 내려받으세요.</div>', unsafe_allow_html=True)
    with st.container(border=True):
        region = st.selectbox(
            "기준지역 선택 · 경기도 및 31개 시군",
            REGIONS,
            index=None,
            format_func=lambda name: "경기도 전체" if name == "경기도" else name,
            placeholder="기준지역을 선택하세요",
            key="region",
        )
    with st.sidebar:
        st.button("로그아웃", on_click=st.session_state.clear)
        st.subheader("작성 정보")
        st.date_input("작성기준일", now_seoul().date(), disabled=True)
        st.caption("현재 공표된 자료를 조회합니다. 과거 공표본 재현은 제공하지 않습니다.")
        st.button("선택 초기화", on_click=reset_selection, use_container_width=True)
        st.divider()
        st.write("자료 활용 안내")
        st.caption("통계별 최신 기준기간이 다릅니다. 조회 결과의 단위·시점·출처를 확인하고 활용하세요.")
        st.caption("인구 · 고용 · 산업")
    if not key:
        st.info("통계 제공 연결이 준비 중입니다. 연결이 완료되면 실제 자료를 조회할 수 있습니다.")
    selection, settings = st.columns([1, 2], gap="large")
    with selection:
        st.subheader("1. 필요한 통계 선택")
        available = {mid: module for mid, module in MODULES.items() if module.enabled}
        categories = list(dict.fromkeys(module.category for module in available.values()))
        category = st.radio("분야", categories, horizontal=True, key="stat_category")
        selected = st.session_state.setdefault("module_selection", [])
        st.markdown(f"**{category} 분야에서 조회할 통계**")
        for mid, module in available.items():
            if module.category == category:
                widget_key = f"pick_{mid}"
                st.session_state.setdefault(widget_key, mid in selected)
                st.checkbox(module.label, key=widget_key, on_change=toggle_module, args=(mid,))
        st.caption("다른 분야의 통계도 함께 선택할 수 있습니다.")
        with st.expander("전체 통계 제공 현황"):
            for item in catalog:
                ready = item["id"] in available
                st.markdown(f"**{item['name']}** · {'조회 가능' if ready else '원천 검토 중'}")
                st.caption(f"활용 확인 {item['evidence']['confirmed_city_count']}/30개 시군 · {item['category']}")
    queries = {}
    with settings:
        st.subheader("2. 통계별 조건 설정")
        if not region or not selected:
            st.markdown('<div class="welcome">자료를 조회하려면 <b>기준지역</b>과 <b>조회할 통계</b>를 선택하세요.<br>통계마다 기간·비교지역을 따로 설정할 수 있습니다.</div>', unsafe_allow_html=True)
        for position, module_id in enumerate(selected):
            module = get_module(module_id)
            with st.container(border=True):
                heading, up, down = st.columns([8, 1, 1])
                heading.markdown(f"**{module.label}**")
                up.button("↑", key=f"up_{module_id}", help="위로 이동", disabled=position == 0, on_click=move_module, args=(module_id, -1))
                down.button("↓", key=f"down_{module_id}", help="아래로 이동", disabled=position == len(selected) - 1, on_click=move_module, args=(module_id, 1))
                st.caption(module.note)
                if not region or not key:
                    st.caption("지역 선택과 자료 연결이 완료되면 조건을 설정할 수 있습니다.")
                    continue
                policy_options = list(module.time_policies)
                if len(policy_options) > 1:
                    policy_options = [None] + policy_options
                policy = st.selectbox("기준시점", policy_options, format_func=lambda value: TIME_LABELS.get(value, "기준시점을 선택하세요"), key=f"policy_{module_id}")
                if policy is None:
                    continue
                try:
                    items, periods = metadata(key, module.source_id)
                    options = available_options(module_id, region, policy, items, periods)
                except DataError as exc:
                    st.info(str(exc))
                    continue
                st.caption(f"원천 수록범위: {options['first_year']}~{options['last_year']}년 · {SOURCES[module.source_id].institution}")
                a, b = st.columns(2)
                with a:
                    end_year = st.selectbox("종료연도", options["end_years"], key=f"end_{module_id}_{region}_{policy}")
                counts = [n for n in options["year_counts"] if n <= end_year - options["first_year"] + 1]
                if not counts:
                    st.info("선택한 종료연도에는 제공 가능한 기간이 없습니다.")
                    continue
                default = module.default_year_count
                count_options = counts if default in counts else [None, *counts]
                index = count_options.index(default) if default in counts else 0
                with b:
                    count = st.selectbox("비교 기간", count_options, index=index, format_func=lambda n: f"{n}개년" if n else "기간을 선택하세요", key=f"count_{module_id}_{region}_{policy}_{end_year}")
                if module.default_year_count is None:
                    st.caption("조사상 최빈 기간이 동률이므로 기간을 직접 선택합니다.")
                comparisons = st.multiselect("비교지역(최대 3개)", options["compare_regions"], key=f"compare_{module_id}_{region}_{policy}")
                supported = ["value", "yoy_pp"] if all(m.kind == "rate" for m in module.metrics) else ["value", "yoy_delta", "yoy_rate"]
                if module_id in {"population_sex", "establishment_industry", "establishment_workers_industry"}:
                    supported.append("share")
                calculations = st.multiselect("산출항목", supported, default=supported[:], format_func=lambda code: CALC_LABELS[code], key=f"calc_{module_id}")
                if count is not None:
                    queries[module_id] = Query(module_id, region, end_year, count, policy, tuple(comparisons), tuple(calculations), now_seoul().date().isoformat())
                    if st.button("이 통계만 조회", key=f"query_{module_id}"):
                        execute_query(queries[module_id], key)
        ready = bool(selected) and len(queries) == len(selected) and bool(key)
        if st.button("선택한 자료 조회", type="primary", use_container_width=True, disabled=not ready):
            for module_id in selected:
                execute_query(queries[module_id], key)
    st.divider()
    st.subheader("3. 조회 결과")
    valid = []
    for module_id in selected:
        if module_id in st.session_state.failures:
            st.error(f"{MODULES[module_id].label}: {st.session_state.failures[module_id]}")
        snapshot = st.session_state.snapshots.get(module_id)
        if snapshot is not None and render_result(snapshot, queries.get(module_id)):
            valid.append(snapshot)
    if valid:
        content = excel_bytes(json.dumps([s.to_dict() for s in valid], ensure_ascii=False, sort_keys=True))
        st.download_button(f"현재 조건과 일치하는 {len(valid)}개 통계 전체 Excel 받기", content, f"{region}_일자리대책_지역현황.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", type="primary")
    elif not st.session_state.snapshots:
        st.caption("자료를 조회하면 통계표와 그래프가 표시됩니다. 개별·전체 Excel 다운로드를 지원합니다.")


if __name__ == "__main__":
    main()
