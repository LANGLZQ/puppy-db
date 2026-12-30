"""文本/日期公式（2026-12-26 小优化）：学 Airtable 公式参考，自己实现。"""
import re, unittest
from datetime import date

from dbcore.core import Database, FormulaError, eval_formula, formula_refs, validate_formula

ROW = {"名称": "苹果", "单价": 5, "数量": 10, "上架日": "2026-12-01",
       "截止": "2026-12-11", "备注": None, "代码": " ab-c "}


class TextFormulaTest(unittest.TestCase):
    def test_concat_with_fields_and_literals(self):
        self.assertEqual(eval_formula("concat({名称}, ' x', {数量})", ROW), "苹果 x10")
        self.assertEqual(eval_formula('concatenate("单价:", {单价})', ROW), "单价:5")
        self.assertEqual(eval_formula("{名称} & '-' & {数量} & '个'", ROW), "苹果-10个")
        self.assertEqual(eval_formula("concat({名称}, {备注}, '!')", ROW), "苹果!")  # None 视空串

    def test_text_functions(self):
        self.assertEqual(eval_formula("upper('abC')", ROW), "ABC")
        self.assertEqual(eval_formula("lower('AbC')", ROW), "abc")
        self.assertEqual(eval_formula("trim({代码})", ROW), "ab-c")
        self.assertEqual(eval_formula("len({名称})", ROW), 2)
        self.assertEqual(eval_formula("left({名称}, 1)", ROW), "苹")
        self.assertEqual(eval_formula("right('abcdef', 2)", ROW), "ef")
        self.assertEqual(eval_formula("right('abc', 0)", ROW), "")
        self.assertEqual(eval_formula("substitute('a-a-a', 'a', 'b')", ROW), "b-b-b")
        self.assertEqual(eval_formula("substitute('a-a-a', 'a', 'b', 1)", ROW), "b-a-a")
        with self.assertRaises(FormulaError):
            eval_formula("left('abc', -1)", ROW)
        with self.assertRaises(FormulaError):
            eval_formula("substitute('abc', '', 'x')", ROW)

    def test_string_literal_escapes_and_refs(self):
        self.assertEqual(eval_formula(r"'it\'s'", ROW), "it's")
        self.assertEqual(eval_formula(r'"a\nb"', ROW), "a\nb")
        self.assertEqual(formula_refs("concat('{不是字段}', {名称})"), ["名称"])
        with self.assertRaises(FormulaError):
            eval_formula("'没闭合", ROW)

    def test_text_compare_and_if(self):
        self.assertEqual(eval_formula("if({名称} = '苹果', '是苹果', '不是')", ROW), "是苹果")
        self.assertEqual(eval_formula("{上架日} < {截止}", ROW), 1.0)
        with self.assertRaises(FormulaError):
            eval_formula("{名称} + 1", ROW)  # 文本做算术明示报错，不猜


class DateFormulaTest(unittest.TestCase):
    def test_today_now_datestr(self):
        self.assertEqual(eval_formula("today()", ROW), date.today().isoformat())
        self.assertRegex(eval_formula("now()", ROW), r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
        self.assertEqual(eval_formula("datestr('2026-12-01 09:30')", ROW), "2026-12-01")

    def test_dateadd_units_and_month_end_clamp(self):
        self.assertEqual(eval_formula("dateadd({上架日}, 10, 'days')", ROW), "2026-12-11")
        self.assertEqual(eval_formula("dateadd('2026-01-31', 1, 'months')", ROW), "2026-02-28")
        self.assertEqual(eval_formula("dateadd('2024-01-31', 1, 'months')", ROW), "2024-02-29")
        self.assertEqual(eval_formula("dateadd('2024-02-29', 1, 'years')", ROW), "2025-02-28")
        self.assertEqual(eval_formula("dateadd('2026-12-01 09:30:00', -1, 'days')", ROW),
                         "2026-11-30 09:30:00")  # 带时间入参保留时间
        with self.assertRaises(FormulaError):
            eval_formula("dateadd('2026-12-01', 1, 'weeks')", ROW)

    def test_datediff_sign_and_is_before_after(self):
        self.assertEqual(eval_formula("datediff({截止}, {上架日}, 'days')", ROW), 10)
        self.assertEqual(eval_formula("datetime_diff({上架日}, {截止}, 'days')", ROW), -10)
        self.assertEqual(eval_formula("datediff('2026-12-01', '2026-12-01')", ROW), 0)
        self.assertEqual(eval_formula("is_before({上架日}, {截止})", ROW), 1.0)
        self.assertEqual(eval_formula("is_after({上架日}, {截止})", ROW), 0.0)
        with self.assertRaises(FormulaError):
            eval_formula("datediff('2026-12-01', '2026-11-01', 'months')", ROW)

    def test_illegal_date_raises(self):
        for expr in ("dateadd('2026-02-30', 1, 'days')", "datediff('昨天', '2026-12-01')",
                     "is_before({单价}, '2026-12-01')", "datestr('2026/12/01')"):
            with self.assertRaises(FormulaError, msg=expr):
                eval_formula(expr, ROW)


class DatetimeFormatTest(unittest.TestCase):
    """datetime_format(date, '格式串')：对标 Airtable DATETIME_FORMAT 的 Moment token。"""

    def test_main_tokens_zero_padded_and_bare(self):
        # 2026-01-05 是周一
        expr = "datetime_format('2026-01-05 09:07:03', 'YYYY-MM-DD HH:mm:ss')"
        self.assertEqual(eval_formula(expr, ROW), "2026-01-05 09:07:03")
        expr = "datetime_format('2026-01-05 09:07:03', 'YY/M/D H:m:s')"
        self.assertEqual(eval_formula(expr, ROW), "26/1/5 9:7:3")
        # 纯日期入参时间按 00:00:00
        self.assertEqual(eval_formula("datetime_format({上架日}, 'YYYY/MM/DD')", ROW),
                         "2026/12/01")

    def test_long_token_priority_and_case_sensitivity(self):
        # MMMM 不能被 MM/MM 或 M 吃掉；MM（月）与 mm（分）大小写敏感
        self.assertEqual(eval_formula(
            "datetime_format('2026-12-05 09:07:03', 'MMMM MMM MM M')", ROW),
            "December Dec 12 12")
        self.assertEqual(eval_formula(
            "datetime_format('2026-12-05 09:07:03', 'MM:mm')", ROW), "12:07")
        self.assertEqual(eval_formula(
            "datetime_format('2026-12-05 09:07:03', 'dddd ddd')", ROW),
            "Saturday Sat")
        self.assertEqual(eval_formula(
            "datetime_format('2026-01-05 09:07:03', 'dddd ddd MMM')", ROW),
            "Monday Mon Jan")

    def test_12hour_and_ampm_boundaries(self):
        cases = [("00:05:00", "12:05 AM am"), ("11:05:00", "11:05 AM am"),
                 ("12:05:00", "12:05 PM pm"), ("13:05:00", "01:05 PM pm"),
                 ("23:05:00", "11:05 PM pm")]
        for time, expected in cases:
            expr = f"datetime_format('2026-12-05 {time}', 'hh:mm A a')"
            self.assertEqual(eval_formula(expr, ROW), expected, msg=expr)
        self.assertEqual(eval_formula(
            "datetime_format('2026-12-05 13:05:00', 'h A')", ROW), "1 PM")
        self.assertEqual(eval_formula(
            "datetime_format('2026-12-05 13:05:00', 'H')", ROW), "13")

    def test_literal_escape_and_plain_chars(self):
        self.assertEqual(eval_formula(
            "datetime_format('2026-12-05', '[Year:] YYYY [MM]')", ROW),
            "Year: 2026 MM")  # 括号内 token 不展开
        self.assertEqual(eval_formula(
            "datetime_format('2026-12-05', 'YYYY年M月D日')", ROW), "2026年12月5日")
        with self.assertRaises(FormulaError):
            eval_formula("datetime_format('2026-12-05', '[未闭合 YYYY')", ROW)

    def test_concat_and_ampersand_combination(self):
        self.assertEqual(eval_formula(
            "concat({名称}, ' ', datetime_format({上架日}, 'M/D'))", ROW), "苹果 12/1")
        self.assertEqual(eval_formula(
            "{名称} & '上架:' & datetime_format({上架日}, 'YYYY年M月')", ROW),
            "苹果上架:2026年12月")
        self.assertEqual(eval_formula(
            "DATETIME_FORMAT({截止}, 'DD MMM YYYY')", ROW), "11 Dec 2026")

    def test_illegal_date_and_non_string_format_raise(self):
        for expr in ("datetime_format('2026-02-30', 'YYYY-MM-DD')",
                     "datetime_format('昨天', 'YYYY')",
                     "datetime_format({单价}, 'YYYY')",
                     "datetime_format('2026-12-05', 123)",
                     "datetime_format('2026-12-05', {数量})",
                     "datetime_format({备注}, 'YYYY')"):
            with self.assertRaises(FormulaError, msg=expr):
                eval_formula(expr, ROW)

    def test_validate_and_formula_field(self):
        self.assertTrue(validate_formula(
            "datetime_format({上架日}, 'YYYY-MM')", ["上架日"]))
        with self.assertRaises(FormulaError):
            validate_formula("datetime_format({上架日})", ["上架日"])  # 参数个数
        with self.assertRaises(FormulaError):
            validate_formula("datetime_format({不存在}, 'YYYY')", ["上架日"])
        db = Database(":memory:")
        db.create_table("商品", [("名称", "text"), ("上架日", "date"),
                                 ("标签", "formula", {"formula":
                                  "{名称} & ' ' & datetime_format({上架日}, 'MMM D, YYYY')"})])
        db.add_row("商品", {"名称": "苹果", "上架日": "2026-12-01"})
        self.assertEqual(db.list_rows("商品")[0]["标签"], "苹果 Dec 1, 2026")
        db.close()


class RegressionAndIntegrationTest(unittest.TestCase):
    def test_old_numeric_formulas_unchanged(self):
        self.assertEqual(eval_formula("{单价} * {数量}", ROW), 50.0)
        self.assertEqual(eval_formula("if({数量} >= 20, {单价} * 0.9, {单价})", ROW), 5.0)
        self.assertEqual(eval_formula("{备注} + 3", ROW), 3.0)  # 空字段数值语境仍按 0
        self.assertEqual(eval_formula("sum(1, 2, max(3, 4)) and not 0", ROW), 1.0)

    def test_validate_text_date_formula(self):
        self.assertTrue(validate_formula(
            "concat({名称}, dateadd({上架日}, 1, 'days'))", ["名称", "上架日"]))
        with self.assertRaises(FormulaError):
            validate_formula("concat({不存在})", ["名称"])
        with self.assertRaises(FormulaError):
            validate_formula("upper('a', 'b')", [])  # 参数个数也校验

    def test_text_formula_field_display_and_csv(self):
        db = Database(":memory:")
        db.create_table("商品", [("名称", "text"), ("数量", "number"), ("上架日", "date"),
                                 ("标签", "formula", {"formula": "{名称} & ' x' & {数量}"}),
                                 ("天数", "formula",
                                  {"formula": "datediff(today(), {上架日}, 'days')"})])
        db.add_row("商品", {"名称": "苹果", "数量": 10, "上架日": "2026-12-01"})
        row = db.list_rows("商品")[0]
        self.assertEqual(row["标签"], "苹果 x10")
        self.assertIsInstance(row["天数"], int)
        self.assertIn("苹果 x10", db.export_csv("商品"))  # 文本结果导出不崩
        self.assertEqual(db.list_rows("商品", search="苹果 x")[0]["名称"], "苹果")
        db.close()


if __name__ == "__main__":
    unittest.main()
