"""Read-only live verification. Credentials are read locally and never printed."""

import json
import os
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import MODULES, SOURCES
from src.engine import available_options, make_snapshot
from src.exporting import export_excel
from src.kosis import KosisClient
from src.models import DataError, Query, now_seoul


def main():
    secret_path = Path(__file__).resolve().parents[1] / ".streamlit/secrets.toml"
    key = os.environ.get("KOSIS_API_KEY", "")
    if not key and secret_path.exists():
        key = tomllib.loads(secret_path.read_text(encoding="utf-8-sig")).get("KOSIS_API_KEY", "")
    client = KosisClient(key)
    report, snapshots = [], []
    metadata = {}
    for module_id in MODULES:
        last_data = []
        module = MODULES[module_id]
        source = SOURCES[module.source_id]
        try:
            if source.id not in metadata:
                metadata[source.id] = (client.metadata(source, "ITM")[0], client.metadata(source, "PRD")[0])
            items, periods = metadata[source.id]
            policy = "half_2" if source.period_code == "S" else module.time_policies[0]
            options = available_options(module_id, "수원시", policy, items, periods)
            count = min(options["year_counts"], key=lambda n: abs(n - 3))
            query = Query(module_id, "수원시", options["last_year"], count, policy, calculations=("value", "yoy_pp") if module_id == "employment_key" else ("value", "yoy_delta", "yoy_rate"), as_of_date=now_seoul().date().isoformat())
            def fetch(source, params):
                nonlocal last_data
                last_data, fetched_at = client.data(source, params)
                return last_data, fetched_at
            snapshot = make_snapshot(query, items, periods, fetch)
            if snapshot.status not in {"ok", "partial"}:
                raise DataError("실제 수치 조회 결과 없음", snapshot.status)
            snapshots.append(snapshot)
            entry = {"module_id": module_id, "status": snapshot.status, "table_id": source.table_id, "periods": snapshot.resolved["reference_periods"], "row_count": len(snapshot.rows), "data_version": snapshot.data_version, "source_url": source.url, "sample": [{k: r[k] for k in ("region", "metric", "category", "reference_period", "value", "unit")} for r in snapshot.rows[:2]]}
        except DataError as exc:
            entry = {"module_id": module_id, "status": exc.status, "message": str(exc), "response_units": sorted({str(r.get('UNIT_NM', '')) for r in last_data}), "response_items": sorted({str(r.get('ITM_NM', '')) for r in last_data})}
        report.append(entry)
        print(json.dumps(entry, ensure_ascii=True), flush=True)
    out = Path("artifacts")
    out.mkdir(exist_ok=True)
    if snapshots:
        (out / "live_verification.xlsx").write_bytes(export_excel(snapshots))
    (out / "live_verification.json").write_text(json.dumps({"verified_at": now_seoul().isoformat(), "modules": report}, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if all(r["status"] in {"ok", "partial"} for r in report) else 1


def verify_ui():
    """Exercise the real app and API together; no fixtures or mocks."""
    from streamlit.testing.v1 import AppTest
    from src.runtime import access_password
    password = access_password()
    if not password:
        raise SystemExit("화면 검증에는 APP_PASSWORD 설정이 필요합니다.")
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=60).run()
    app.text_input(key="password_input").input(password)
    next(b for b in app.button if b.label == "접속").click().run()
    app.selectbox(key="region").select("수원시").run()
    app.checkbox(key="pick_population_total").check().run()
    app.radio(key="stat_category").set_value("고용").run()
    app.checkbox(key="pick_employment_key").check().run()
    app.radio(key="stat_category").set_value("산업").run()
    app.checkbox(key="pick_establishment_industry").check().run()
    app.selectbox(key="policy_employment_key").select("half_2").run()
    next(w for w in app.selectbox if str(w.key).startswith("count_employment_key")).select(3).run()
    next(b for b in app.button if b.label == "선택한 자료 조회").click().run()
    passed = not app.exception and not app.error and len(app.table) == 3
    snapshots = list(app.session_state["snapshots"].values())
    report = {"verified_at": now_seoul().isoformat(), "status": "ok" if passed else "error", "table_count": len(app.table), "exception_count": len(app.exception), "modules": [{"id": s.module_id, "status": s.status, "periods": s.resolved["reference_periods"], "data_version": s.data_version} for s in snapshots]}
    out = Path("artifacts")
    out.mkdir(exist_ok=True)
    (out / "ui_verification.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if passed:
        (out / "ui_verification.xlsx").write_bytes(export_excel(snapshots))
    print(json.dumps(report, ensure_ascii=True))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(verify_ui() if "--ui" in sys.argv else main())
