import io
import unittest

from openpyxl import load_workbook

from src.engine import make_snapshot
from src.exporting import display_frame, export_excel, safe_text, table_frame, unique_sheet_name
from .helpers import POP_ITEMS, POP_PERIODS, fetch, population_rows, query


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.snapshot = make_snapshot(query(), POP_ITEMS, POP_PERIODS, fetch(population_rows()))

    def test_excel_numbers_missing_and_provenance(self):
        book = load_workbook(io.BytesIO(export_excel([self.snapshot])), data_only=False)
        sheet = book[self.snapshot.label]
        self.assertIsInstance(sheet.cell(2, 5).value, (int, float))
        self.assertEqual(sheet.cell(2, 5).value, 0)
        self.assertIsNone(sheet.cell(2, 6).value)
        self.assertEqual(sheet.cell(2, 9).value, 150)
        manifest = list(book["조회조건·출처"].values)
        self.assertTrue(any(self.snapshot.result_id in str(row) for row in manifest))
        self.assertTrue(any("DT_1B040A3" in str(row) for row in manifest))
        self.assertTrue(any("_원자료" in name for name in book.sheetnames))

    def test_formula_like_strings_stay_text(self):
        self.snapshot.label = "=HYPERLINK(A1)"
        self.snapshot.rows[0]["region"] = "=1+1"
        book = load_workbook(io.BytesIO(export_excel([self.snapshot])))
        for sheet in book:
            for row in sheet:
                for cell in row:
                    self.assertNotEqual(cell.data_type, "f")
        self.assertEqual(safe_text(-1), -1)
        self.assertEqual(safe_text("  =1+1"), "'  =1+1")

    def test_sheet_names_case_and_length(self):
        used = set()
        names = [unique_sheet_name("a" * 40, used), unique_sheet_name("A" * 40, used), unique_sheet_name("a/b*c?d", used)]
        self.assertEqual(len({n.casefold() for n in names}), 3)
        self.assertTrue(all(len(n) <= 31 for n in names))
        self.assertNotIn("/", names[-1])

    def test_table_and_exports_use_fixed_snapshot(self):
        frame = table_frame(self.snapshot)
        self.assertEqual(frame["2025-12"].iloc[0], 150)
        self.assertEqual(display_frame(self.snapshot)["2022-12"].iloc[0], "—")
        self.assertEqual(self.snapshot.rows[-1]["value"], 150)


if __name__ == "__main__":
    unittest.main()
