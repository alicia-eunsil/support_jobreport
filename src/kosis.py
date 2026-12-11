from __future__ import annotations

import re
import threading
import time
from collections import defaultdict

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .models import DataError, Source, now_seoul

META_URL = "https://kosis.kr/openapi/statisticsData.do"
DATA_URL = "https://kosis.kr/openapi/Param/statisticsParameterData.do"


class KosisClient:
    def __init__(self, api_key: str):
        if not api_key.strip():
            raise DataError("통계 제공 연결이 준비 중입니다. 운영자에게 문의해 주세요.", "not_enabled")
        self._api_key = api_key.strip()
        self._session = requests.Session()
        self._session.mount("https://", HTTPAdapter(max_retries=Retry(total=2, backoff_factor=0.5, status_forcelist=(429, 502, 503, 504), allowed_methods=("GET",), respect_retry_after_header=False)))
        self._lock = threading.Lock()
        self._last_request = 0.0

    def _request(self, endpoint: str, params: dict) -> tuple[list[dict], str]:
        # Lock also protects the shared requests.Session and limits request bursts.
        with self._lock:
            delay = 0.3 - (time.monotonic() - self._last_request)
            if delay > 0:
                time.sleep(delay)
            try:
                response = self._session.get(endpoint, params={"apiKey": self._api_key, "format": "json", "jsonVD": "Y", **params}, timeout=(5, 25), allow_redirects=False)
                self._last_request = time.monotonic()
                if response.status_code != 200:
                    raise DataError(f"원천 통계 서버가 응답하지 않았습니다(HTTP {response.status_code}). 잠시 후 재시도해 주세요.")
                try:
                    payload = response.json()
                except ValueError:
                    raise DataError("원천 통계 서버에서 정상 자료를 받지 못했습니다. 잠시 후 재시도해 주세요.") from None
            except requests.RequestException:
                # requests exceptions contain the full URL, including apiKey.
                raise DataError("원천 통계 서버 연결이 지연되거나 중단되었습니다. 잠시 후 재시도해 주세요.") from None
        if isinstance(payload, list) and payload and isinstance(payload[0], dict) and "err" in payload[0]:
            payload = payload[0]
        if isinstance(payload, dict):
            code = str(payload.get("err", "unknown"))
            if code == "30":
                return [], now_seoul().isoformat(timespec="seconds")
            message = {"10": "API 인증 설정을 확인해 주세요.", "11": "API 인증 또는 활용 신청 상태를 확인해 주세요.", "20": "원천 통계 조회 조건을 확인해 주세요.", "40": "API 호출 한도에 도달했습니다. 잠시 후 재시도해 주세요."}.get(code, "원천 통계 API에서 오류를 반환했습니다.")
            raise DataError(f"{message} (KOSIS {code})")
        if not isinstance(payload, list) or any(not isinstance(row, dict) for row in payload):
            raise DataError("원천 통계 응답 형식이 변경되었습니다. 운영자의 확인이 필요합니다.")
        return payload, now_seoul().isoformat(timespec="seconds")

    def metadata(self, source: Source, kind: str) -> tuple[list[dict], str]:
        if kind not in {"ITM", "PRD", "CMMT", "NCD"}:
            raise DataError("지원하지 않는 설명자료 요청입니다.", "invalid_condition")
        return self._request(META_URL, {"method": "getMeta", "type": kind, "orgId": source.org_id, "tblId": source.table_id})

    def data(self, source: Source, params: dict) -> tuple[list[dict], str]:
        allowed = {"itmId", "objL1", "objL2", "objL3", "objL4", "startPrdDe", "endPrdDe"}
        if set(params) - allowed:
            raise DataError("지원하지 않는 통계 조회 조건입니다.", "invalid_condition")
        return self._request(DATA_URL, {"method": "getList", "orgId": source.org_id, "tblId": source.table_id, "prdSe": source.period_code, "smblChk": "Y", **params})


def dimensions(metadata: list[dict]) -> dict[str, list[dict]]:
    result = defaultdict(list)
    for row in metadata:
        if "OBJ_ID" in row and "ITM_ID" in row:
            result[row["OBJ_ID"]].append(row)
    return dict(result)


def normalize_region(name: str) -> str:
    value = re.sub(r"\s+", "", name).replace("특례시", "시")
    if value.startswith("경기도") and value != "경기도":
        value = value[3:]
    if value.startswith("경기") and value != "경기도":
        value = value[2:]
    return value


def resolve_region(source: Source, metadata: list[dict], region: str) -> str:
    candidates = [r for r in dimensions(metadata).get(source.region_axis, []) if normalize_region(str(r.get("ITM_NM", ""))) == normalize_region(region)]
    # Duplicate names are ambiguous; never choose an arbitrary code.
    codes = {str(r["ITM_ID"]) for r in candidates}
    if len(codes) != 1:
        raise DataError(f"이 통계표에는 {region}의 동일 기준 자료가 없거나 지역코드 확인이 필요합니다.", "invalid_condition")
    return codes.pop()


def annual_bounds(source: Source, periods: list[dict], policy: str) -> tuple[int, int]:
    names = {"Y": {"년", "연", "Y", "A"}, "S": {"반기", "S"}}
    row = next((r for r in periods if r.get("PRD_SE") in names[source.period_code]), None)
    if row is None:
        raise DataError("이 통계표의 제공 주기를 확인할 수 없습니다.", "no_data")
    start, end = str(row["STRT_PRD_DE"]), str(row["END_PRD_DE"])
    first, last = int(start[:4]), int(end[:4])
    if source.period_code == "S":
        half = int(policy[-1])
        def extract_half(value: str) -> int:
            match = re.search(r"([12])/2", value)
            return int(match.group(1)) if match else int(re.sub(r"\D", "", value)[4:6])
        if half < extract_half(start):
            first += 1
        if half > extract_half(end):
            last -= 1
    return first, last
