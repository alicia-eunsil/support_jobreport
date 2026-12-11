import copy
import unittest

from src.config import SOURCES
from src.engine import available_options, cagr, changes, make_snapshot, parse_value
from src.kosis import annual_bounds, resolve_region
from src.models import DataError
from .helpers import BUS_ITEMS, BUS_PERIODS, EMP_ITEMS, EMP_PERIODS, FIXTURE, POP_ITEMS, POP_PERIODS, fetch, population_rows, query, raw_row


class CalculationTests(unittest.TestCase):
    def test_zero_missing_and_suppression_remain_distinct(self):
        self.assertEqual(parse_value("0"), (0, "available"))
        self.assertEqual(parse_value("*"), (None, "suppressed"))
        self.assertEqual(parse_value("..."), (None, "not_collected"))
        self.assertEqual(parse_value("1,234"), (1234, "available"))
        with self.assertRaises(DataError):
            parse_value("NaN")

    def test_zero_denominator_and_missing_previous(self):
        self.assertIsNone(changes(100, 0, "count")["yoy_rate"])
        self.assertEqual(changes(0, 100, "count")["yoy_rate"], -100)
        self.assertIsNone(changes(0, None, "count")["yoy_delta"])

    def test_pp_and_cagr_elapsed_years(self):
        self.assertEqual(changes(68.0, 67.7, "rate")["yoy_pp"], 0.3)
        self.assertIsNone(changes(68.0, 67.7, "rate")["yoy_rate"])
        self.assertAlmostEqual(cagr(100, 146.41, 4), 10)
        self.assertIsNone(cagr(0, 1, 4))


class QueryTests(unittest.TestCase):
    def test_six_years_missing_middle_not_skipped(self):
        snapshot = make_snapshot(query(year_count=6), POP_ITEMS, POP_PERIODS, fetch(population_rows()))
        self.assertEqual(len(snapshot.rows), 6)
        self.assertEqual(snapshot.status, "partial")
        self.assertEqual(snapshot.rows[1]["value"], 0)
        self.assertIsNone(snapshot.rows[2]["value"])
        self.assertIsNone(snapshot.rows[3]["yoy_delta"])

    def test_extra_preceding_year_and_zero_preserved(self):
        snapshot = make_snapshot(query(), POP_ITEMS, POP_PERIODS, fetch(population_rows()))
        self.assertEqual(snapshot.rows[0]["yoy_delta"], -100)
        self.assertTrue(any("2020" in text for text in snapshot.warnings))
        self.assertEqual(snapshot.rows[-1]["yoy_delta"], 20)

    def test_duplicate_observations_rejected(self):
        rows = population_rows()
        with self.assertRaises(DataError):
            make_snapshot(query(), POP_ITEMS, POP_PERIODS, fetch(rows + [rows[-1]]))

    def test_unit_mismatch_rejected(self):
        rows = population_rows()
        rows[0]["UNIT_NM"] = "천명"
        with self.assertRaisesRegex(DataError, "단위"):
            make_snapshot(query(), POP_ITEMS, POP_PERIODS, fetch(rows))

    def test_invalid_requests_do_not_call_api(self):
        def no_fetch(*_):
            self.fail("검증 실패 요청에서 원천을 호출함")
        for changeset in [{"end_year": 2026}, {"year_count": 99}, {"region": "임의 지역"}, {"time_policy": "monthly"}, {"as_of_date": "2020-01-01"}, {"calculations": ("value", "SQL")}]:
            with self.subTest(changeset=changeset), self.assertRaises(DataError):
                make_snapshot(query(**changeset), POP_ITEMS, POP_PERIODS, no_fetch)

    def test_gapyeong_not_excluded_by_survey(self):
        self.assertEqual(resolve_region(SOURCES["resident"], POP_ITEMS, "가평군"), "41820")
        snapshot = make_snapshot(query(region="가평군"), POP_ITEMS, POP_PERIODS, fetch(population_rows("41820")))
        self.assertGreater(len(snapshot.rows), 0)

    def test_comparison_needs_common_periods(self):
        with self.assertRaisesRegex(DataError, "동일 기준"):
            make_snapshot(query(compare_regions=("경기도",)), POP_ITEMS, POP_PERIODS, fetch(population_rows()))

    def test_unexpected_source_and_dimensions_rejected(self):
        rows = population_rows()
        rows[0]["TBL_ID"] = "OTHER"
        with self.assertRaises(DataError):
            make_snapshot(query(), POP_ITEMS, POP_PERIODS, fetch(rows))
        items = copy.deepcopy(POP_ITEMS) + [{"OBJ_ID": "B", "ITM_ID": "sex", "ITM_NM": "남"}]
        with self.assertRaises(DataError):
            make_snapshot(query(), items, POP_PERIODS, fetch([]))

    def test_signature_changes_with_conditions(self):
        self.assertNotEqual(query().signature, query(year_count=3).signature)
        self.assertEqual(query().signature, query().signature)


class EmploymentTests(unittest.TestCase):
    def rows(self):
        return [raw_row("DT_1ES3A01S", period, code, value, region="3101", unit="", cycle="S", item_name=label) for period, value in FIXTURE["employment_rate"] for code, label in [("T6", "경제활동참가율 (％)"), ("T7", "고용률 (%)"), ("T8", "실업률 (％)"), ("T11", "15~64세 고용률 (%)")]]

    def test_same_half_and_explicit_item_units(self):
        q = query("employment_key", end_year=2024, year_count=2, time_policy="half_1", calculations=("value", "yoy_pp"))
        snap = make_snapshot(q, EMP_ITEMS, EMP_PERIODS, fetch(self.rows()))
        rows = [r for r in snap.rows if r["metric_id"] == "employment_rate_15plus"]
        self.assertEqual([r["value"] for r in rows], [67.7, 68.0])
        self.assertEqual(rows[-1]["yoy_pp"], 0.3)
        self.assertEqual(rows[-1]["unit_basis"], "원천 항목명에 명시된 단위")
        self.assertEqual(rows[-1]["reference_period"], "2024-H1")

    def test_missing_item_unit_not_guessed(self):
        rows = self.rows()
        rows[0]["ITM_NM"] = "단위 없음"
        with self.assertRaises(DataError):
            make_snapshot(query("employment_key", end_year=2024, year_count=2, time_policy="half_1", calculations=("value",)), EMP_ITEMS, EMP_PERIODS, fetch(rows))

    def test_province_not_summed_from_cities(self):
        with self.assertRaises(DataError):
            available_options("employment_key", "경기도", "half_1", EMP_ITEMS, EMP_PERIODS)

    def test_half_bounds_do_not_invent_future_half(self):
        periods = [{"PRD_SE": "반기", "STRT_PRD_DE": "2013 1/2", "END_PRD_DE": "2026 1/2"}]
        self.assertEqual(annual_bounds(SOURCES["employment"], periods, "half_2"), (2013, 2025))


class BusinessTests(unittest.TestCase):
    def test_industry_dimension_and_explicit_denominator(self):
        rows = [raw_row("DT_1K63001_FRM101", y, "T001", v, region="001", unit="개", org="210", category=c) for y, c, v in FIXTURE["business"]]
        q = query("establishment_industry", end_year=2023, year_count=2, time_policy="annual", calculations=("value", "share"))
        snap = make_snapshot(q, BUS_ITEMS, BUS_PERIODS, fetch(rows))
        latest_a = next(r for r in snap.rows if r["year"] == 2023 and r["category_id"] == "A")
        self.assertEqual(latest_a["share"], 25)
        self.assertEqual(snap.resolved["region_codes"], {"001": "수원시"})
        self.assertEqual(snap.source["org_id"], "210")


if __name__ == "__main__":
    unittest.main()
