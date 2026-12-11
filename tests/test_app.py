import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from .helpers import POP_ITEMS, POP_PERIODS, population_rows
from src.models import DataError, now_seoul


class AppTests(unittest.TestCase):
    def test_start_without_key_and_without_network(self):
        with patch("src.runtime.api_key", return_value=""), patch("src.runtime.metadata") as network:
            app = AppTest.from_file("app.py", default_timeout=20).run()
            self.assertEqual(len(app.exception), 0)
            self.assertTrue(any("준비 중" in box.value for box in app.info))
            network.assert_not_called()

    def test_query_then_condition_change_blocks_old_result(self):
        with patch("src.runtime.api_key", return_value="fixture-only"), patch("src.runtime.metadata", return_value=(POP_ITEMS, POP_PERIODS)), patch("src.runtime.data", return_value=(population_rows(), now_seoul().isoformat())):
            app = AppTest.from_file("app.py", default_timeout=30).run()
            app.selectbox(key="region").select("수원시").run()
            app.multiselect(key="module_selection").select("population_total").run()
            button = next(b for b in app.button if b.label == "선택한 자료 조회")
            button.click().run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(len(app.table), 1)
            self.assertEqual([b.label for b in app.get("download_button")],
                             ["Excel 받기", "현재 조건과 일치하는 1개 통계 전체 Excel 받기"])
            period_widget = next(box for box in app.selectbox if box.label == "비교 기간")
            period_widget.select(3).run()
            self.assertEqual(len(app.exception), 0)
            self.assertTrue(any("변경" in warning.value for warning in app.warning))
            self.assertEqual(len(app.table), 0)

    def test_partial_failure_keeps_successful_module(self):
        def data_response(key, source_id, params):
            if "+" in params["itmId"]:
                raise DataError("합성 fixture의 일부 실패")
            return population_rows(), now_seoul().isoformat()
        with patch("src.runtime.api_key", return_value="fixture-only"), patch("src.runtime.metadata", return_value=(POP_ITEMS, POP_PERIODS)), patch("src.runtime.data", side_effect=data_response):
            app = AppTest.from_file("app.py", default_timeout=30).run()
            app.selectbox(key="region").select("수원시").run()
            app.multiselect(key="module_selection").select("population_total").select("population_sex").run()
            next(b for b in app.button if b.label == "선택한 자료 조회").click().run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(len(app.table), 1)
            self.assertTrue(any("성별 인구" in box.value for box in app.error))


if __name__ == "__main__":
    unittest.main()
