import unittest
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from .helpers import EMP_ITEMS, EMP_PERIODS, POP_ITEMS, POP_PERIODS, population_rows
from src.models import DataError, now_seoul


APP_PATH = str(Path(__file__).resolve().parents[1] / "app.py")


class AppTests(unittest.TestCase):
    def setUp(self):
        self.password = "테스트 전용 암호"
        setting = patch("src.runtime.access_password", return_value=self.password)
        self.password_setting = setting.start()
        self.addCleanup(setting.stop)

    def submit_password(self, app, value):
        app.text_input(key="password_input").input(value)
        next(button for button in app.button if button.label == "접속").click().run()
        self.assertEqual(len(app.exception), 0)

    def authenticated_app(self):
        app = AppTest.from_file(APP_PATH, default_timeout=30).run()
        self.submit_password(app, self.password)
        return app

    def test_unconfigured_and_incorrect_password_block_access(self):
        with patch("src.runtime.api_key") as key:
            self.password_setting.return_value = ""
            app = AppTest.from_file(APP_PATH).run()
            self.assertFalse(app.exception)
            self.assertFalse(app.text_input)
            self.assertFalse(app.selectbox)
            self.password_setting.return_value = self.password
            app.run()
            self.submit_password(app, "wrong")
            self.assertTrue(app.error)
            self.assertFalse(app.selectbox)
            self.assertFalse(app.get("download_button"))
            key.assert_not_called()

    def test_rotation_and_logout_require_password_again(self):
        with patch("src.runtime.api_key", return_value=""):
            app = self.authenticated_app()
            self.assertIsNone(app.selectbox(key="region").value)
            self.password_setting.return_value = "교체한 테스트 암호"
            app.run()
            self.assertFalse(app.selectbox)
            self.submit_password(app, self.password_setting.return_value)
            next(button for button in app.button if button.label == "로그아웃").click().run()
            self.assertFalse(app.exception)
            self.assertFalse(app.selectbox)
            self.assertTrue(app.text_input(key="password_input"))

    def test_start_without_key_and_without_network(self):
        with patch("src.runtime.api_key", return_value=""), patch("src.runtime.metadata") as network:
            app = self.authenticated_app()
            self.assertEqual(len(app.exception), 0)
            region = app.main.selectbox(key="region")
            municipalities = (
                "가평군 고양시 과천시 광명시 광주시 구리시 군포시 김포시 남양주시 동두천시 "
                "부천시 성남시 수원시 시흥시 안산시 안성시 안양시 양주시 양평군 여주시 연천군 "
                "오산시 용인시 의왕시 의정부시 이천시 파주시 평택시 포천시 하남시 화성시"
            ).split()
            self.assertEqual(region.options, ["경기도 전체", *municipalities])
            self.assertIsNone(region.value)
            self.assertTrue(any("KOSIS_API_KEY" in box.value for box in app.warning))
            region.select("수원시").run()
            app.checkbox(key="pick_population_total").check().run()
            self.assertFalse(any(b.label == "선택한 자료 조회" for b in app.button))
            network.assert_not_called()

    def test_category_switch_keeps_selection_and_order(self):
        with patch("src.runtime.api_key", return_value="fixture"), patch("src.runtime.metadata", return_value=(POP_ITEMS, POP_PERIODS)):
            app = self.authenticated_app()
            app.selectbox(key="region").select("수원시").run()
            self.assertEqual([box.label for box in app.checkbox], ["전체 인구 규모·추이", "성별 인구"])
            app.checkbox(key="pick_population_total").check().run()
            app.radio(key="stat_category").set_value("고용").run()
            self.assertEqual([box.label for box in app.checkbox], ["주요 고용지표", "경제활동인구·취업자·실업자 총괄", "비경제활동인구"])
            app.checkbox(key="pick_employment_key").check().run()
            app.button(key="up_employment_key").click().run()
            app.radio(key="stat_category").set_value("인구").run()
            self.assertTrue(app.checkbox(key="pick_population_total").value)
            self.assertEqual(app.session_state["module_selection"], ["employment_key", "population_total"])
            app.checkbox(key="pick_population_total").uncheck().run()
            self.assertEqual(app.session_state["module_selection"], ["employment_key"])
            next(b for b in app.button if b.label == "선택 초기화").click().run()
            app.radio(key="stat_category").set_value("고용").run()
            self.assertFalse(app.checkbox(key="pick_employment_key").value)
            self.assertFalse(app.session_state["module_selection"])

    def test_query_then_condition_change_blocks_old_result(self):
        with patch("src.runtime.api_key", return_value="fixture-only"), patch("src.runtime.metadata", return_value=(POP_ITEMS, POP_PERIODS)), patch("src.runtime.data", return_value=(population_rows(), now_seoul().isoformat())):
            app = self.authenticated_app()
            app.selectbox(key="region").select("수원시").run()
            app.checkbox(key="pick_population_total").check().run()
            button = next(b for b in app.button if b.label == "선택한 자료 조회")
            button.click().run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(len(app.table), 1)
            self.assertEqual([b.label for b in app.get("download_button")],
                             ["Excel 받기"])
            app.selectbox(key="region").select("가평군").run()
            self.assertEqual(len(app.exception), 0)
            self.assertTrue(any("변경" in warning.value for warning in app.warning))
            self.assertEqual(len(app.table), 0)
            self.assertEqual(len(app.get("download_button")), 0)

    def test_employment_requires_half_and_period_before_query(self):
        with patch("src.runtime.api_key", return_value="fixture"), patch("src.runtime.metadata", return_value=(EMP_ITEMS, EMP_PERIODS)):
            app = self.authenticated_app()
            app.selectbox(key="region").select("수원시").run()
            app.radio(key="stat_category").set_value("고용").run()
            app.checkbox(key="pick_employment_key").check().run()
            self.assertTrue(next(b for b in app.button if b.label == "선택한 자료 조회").disabled)
            app.radio(key="policy_employment_key").set_value("half_2").run()
            period = next(box for box in app.selectbox if box.label == "조회할 기간")
            self.assertIsNone(period.value)
            period.select(2).run()
            self.assertFalse(app.exception)
            self.assertFalse(next(b for b in app.button if b.label == "선택한 자료 조회").disabled)
            self.assertTrue(any("2023~2024년" in cap.value for cap in app.caption))

    def test_partial_failure_keeps_successful_module(self):
        def data_response(key, source_id, params):
            if "+" in params["itmId"]:
                raise DataError("합성 fixture의 일부 실패")
            return population_rows(), now_seoul().isoformat()
        with patch("src.runtime.api_key", return_value="fixture-only"), patch("src.runtime.metadata", return_value=(POP_ITEMS, POP_PERIODS)), patch("src.runtime.data", side_effect=data_response):
            app = self.authenticated_app()
            app.selectbox(key="region").select("수원시").run()
            app.checkbox(key="pick_population_total").check().run()
            app.checkbox(key="pick_population_sex").check().run()
            next(b for b in app.button if b.label == "선택한 자료 조회").click().run()
            self.assertEqual(len(app.exception), 0)
            self.assertEqual(len(app.table), 1)
            self.assertTrue(any("성별 인구" in box.value for box in app.error))


if __name__ == "__main__":
    unittest.main()
