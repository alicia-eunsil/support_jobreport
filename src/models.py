from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

SEOUL = timezone(timedelta(hours=9))
RULE_VERSION = "2026-12-11.1"


def now_seoul() -> datetime:
    return datetime.now(SEOUL)


class DataError(Exception):
    """A safe, user-facing error. Never include request URLs or credentials."""

    def __init__(self, message: str, status: str = "error"):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Metric:
    id: str
    item_code: str
    label: str
    unit: str
    kind: str = "count"
    decimals: int = 0


@dataclass(frozen=True)
class Source:
    id: str
    org_id: str
    table_id: str
    label: str
    institution: str
    period_code: str
    region_axis: str
    region_param: str
    geography: str
    definition: str
    classification: str = "해당 없음"
    category_axis: str | None = None
    category_param: str | None = None
    category_codes: tuple[str, ...] = ()

    @property
    def url(self) -> str:
        return f"https://kosis.kr/statHtml/statHtml.do?orgId={self.org_id}&tblId={self.table_id}"


@dataclass(frozen=True)
class Module:
    id: str
    label: str
    category: str
    source_id: str
    metrics: tuple[Metric, ...]
    allowed_year_counts: tuple[int, ...]
    default_year_count: int | None
    time_policies: tuple[str, ...]
    note: str
    enabled: bool = True


@dataclass(frozen=True)
class Query:
    module_id: str
    region: str
    end_year: int
    year_count: int
    time_policy: str
    compare_regions: tuple[str, ...] = ()
    calculations: tuple[str, ...] = ("value", "yoy_delta", "yoy_rate")
    as_of_date: str = ""

    @property
    def signature(self) -> str:
        import hashlib
        import json

        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()


@dataclass
class Snapshot:
    module_id: str
    label: str
    status: str
    request: dict[str, Any]
    resolved: dict[str, Any]
    rows: list[dict[str, Any]]
    source: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    generated_at: str = ""
    result_id: str = ""
    data_version: str = ""
    rule_version: str = RULE_VERSION
    signature: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
