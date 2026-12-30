import contextlib, hashlib, io, json, sys, tempfile, unittest
from datetime import date, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dbcore.core import Database
from dbcore.cli import main as cli_main

def tasks_db():
    db = Database()
    db.create_table("任务", [("标题", "text"), ("开始", "date"), ("结束", "date"),
                             ("备注", "text"), ("负责人", "text")])
    return db

def day_of(view, iso):
    return next(d for d in view["days"] if d["date"] == iso)

class TestCalendar(unittest.TestCase):
    def setUp(self): self.db = tasks_db()
    def tearDown(self): self.db.close()

    def test_month_grid_monday_start_padding_and_placement(self):
        rid = self.db.add_row("任务", {"标题": "月中", "开始": "2026-12-15"})
        v = self.db.calendar_view("任务", "开始", month="2026-12")
        self.assertEqual(v["view"], "month")
        self.assertEqual(v["range_start"], "2026-11-30")  # 12月1日周二，前补周一
        self.assertEqual(v["range_end"], "2027-01-03")
        self.assertEqual(len(v["days"]) % 7, 0)
        self.assertEqual(v["days"][0]["weekday"], 0)  # 周一起始
        self.assertTrue(day_of(v, "2026-11-30")["out_of_month"])
        self.assertTrue(day_of(v, "2027-01-01")["out_of_month"])
        self.assertFalse(day_of(v, "2026-12-15")["out_of_month"])
        card = day_of(v, "2026-12-15")["cards"][0]
        self.assertEqual(card["id"], rid)
        self.assertEqual(card["fields"], {"标题": "月中"})  # 空字段不显示
        self.assertEqual((card["span_days"], card["is_start"], card["is_end"]),
                         (1, True, True))
        self.assertEqual(v["placed_count"], 1)

    def test_default_month_is_current_and_bad_month_rejected(self):
        v = self.db.calendar_view("任务", "开始")
        self.assertEqual(v["month"], date.today().strftime("%Y-%m"))
        for bad in ("2026-13", "2026/12", "12"):
            with self.assertRaises(ValueError):
                self.db.calendar_view("任务", "开始", month=bad)

    def test_undated_invalid_and_outside_counted_not_placed(self):
        self.db.add_row("任务", {"标题": "无日期"})
        bad = self.db.add_row("任务", {"标题": "坏日期", "开始": "2026-12-15"})
        self.db.conn.execute("UPDATE 任务 SET 开始='昨天' WHERE _id=?", (bad,))
        self.db.conn.commit()
        self.db.add_row("任务", {"标题": "期外", "开始": "2027-03-01"})
        v = self.db.calendar_view("任务", "开始", month="2026-12")
        self.assertEqual((v["undated_count"], v["invalid_count"],
                          v["outside_count"], v["placed_count"]), (1, 1, 1, 0))
        self.assertEqual(v["invalid_ids"], [bad])

    def test_range_expands_across_month_with_span_marks(self):
        rid = self.db.add_row("任务", {"标题": "跨月", "开始": "2026-12-30",
                                       "结束": "2027-01-02"})
        v = self.db.calendar_view("任务", "开始", "结束", month="2026-12")
        hits = [d["date"] for d in v["days"]
                if any(c["id"] == rid for c in d["cards"])]
        self.assertEqual(hits, ["2026-12-30", "2026-12-31",
                                "2027-01-01", "2027-01-02"])
        first = day_of(v, "2026-12-30")["cards"][0]
        mid = day_of(v, "2026-12-31")["cards"][0]
        last = day_of(v, "2027-01-02")["cards"][0]
        self.assertEqual((first["start"], first["end"], first["span_days"],
                          first["is_range"]), ("2026-12-30", "2027-01-02", 4, True))
        self.assertTrue(first["is_start"] and not first["is_end"])
        self.assertFalse(mid["is_start"] or mid["is_end"])
        self.assertTrue(last["is_end"] and not last["is_start"])
        self.assertEqual(v["placed_count"], 1)  # 一条记录展开多天只计一条

    def test_invalid_range_counted_not_expanded(self):
        rid = self.db.add_row("任务", {"标题": "坏区间", "开始": "2026-12-10",
                                       "结束": "2026-12-05"})
        v = self.db.calendar_view("任务", "开始", "结束", month="2026-12")
        self.assertEqual((v["invalid_range_count"], v["invalid_range_ids"],
                          v["placed_count"]), (1, [rid], 0))
        self.assertFalse(any(d["cards"] for d in v["days"]))

    def test_week_view_seven_days_containing_anchor(self):
        self.db.add_row("任务", {"标题": "周三任务", "开始": "2026-12-16"})
        v = self.db.calendar_view("任务", "开始", week="2026-12-16")
        self.assertEqual(v["view"], "week")
        self.assertEqual((v["range_start"], v["range_end"], len(v["days"])),
                         ("2026-12-14", "2026-12-20", 7))  # 周一到周日
        self.assertEqual(day_of(v, "2026-12-16")["count"], 1)
        with self.assertRaises(ValueError):
            self.db.calendar_view("任务", "开始", month="2026-12", week="2026-12-16")
        with self.assertRaises(ValueError):
            self.db.calendar_view("任务", "开始", week="不是日期")

    def test_card_fields_explicit_and_default_excludes_date_fields(self):
        self.db.add_row("任务", {"标题": "a", "开始": "2026-12-15",
                                 "负责人": "小明"})
        v = self.db.calendar_view("任务", "开始", "结束", month="2026-12")
        self.assertEqual(v["card_fields"], ["标题", "备注", "负责人"])
        self.assertEqual(day_of(v, "2026-12-15")["cards"][0]["fields"],
                         {"标题": "a", "负责人": "小明"})
        v2 = self.db.calendar_view("任务", "开始", month="2026-12",
                                   card_fields="备注,标题")
        self.assertEqual(day_of(v2, "2026-12-15")["cards"][0]["fields"],
                         {"标题": "a"})
        with self.assertRaises(ValueError):
            self.db.calendar_view("任务", "开始", card_fields=["不存在"])

    def test_non_date_field_rejected_formula_date_supported_readonly(self):
        for bad in ("标题", "不存在"):
            with self.assertRaises(ValueError):
                self.db.calendar_view("任务", bad, month="2026-12")
        with self.assertRaises(ValueError):
            self.db.calendar_view("任务", "开始", "标题", month="2026-12")
        with self.assertRaises(ValueError):
            self.db.calendar_view("任务", "开始", "开始", month="2026-12")
        self.db.add_field("任务", "截止", "formula",
                          formula="dateadd({开始}, 3, 'days')")
        rid = self.db.add_row("任务", {"标题": "a", "开始": "2026-12-15"})
        v = self.db.calendar_view("任务", "截止", month="2026-12")
        self.assertEqual(day_of(v, "2026-12-18")["cards"][0]["id"], rid)
        with self.assertRaises(ValueError):  # 公式只读不能改期写回
            self.db.calendar_move("任务", rid, "截止", "2026-12-20")

    def test_move_preview_readonly_yes_writeback_and_undo(self):
        rid = self.db.add_row("任务", {"标题": "a", "开始": "2026-12-15"})
        hist = len(self.db.history())
        plan = self.db.preview_calendar_move("任务", rid, "开始", "2026-12-20")
        self.assertFalse(plan["executed"])
        self.assertEqual((plan["from"], plan["to"], plan["delta_days"]),
                         ("2026-12-15", "2026-12-20", 5))
        self.assertEqual(self.db.get_row("任务", rid)["开始"], "2026-12-15")
        self.assertEqual(len(self.db.history()), hist)
        r = self.db.calendar_move("任务", rid, "开始", "2026-12-20")
        self.assertTrue(r["executed"] and r["changed"])
        self.assertEqual(self.db.get_row("任务", rid)["开始"], "2026-12-20")
        self.db.undo_last(confirmed=True)
        self.assertEqual(self.db.get_row("任务", rid)["开始"], "2026-12-15")

    def test_move_shift_end_keeps_span_and_undo_restores_both(self):
        rid = self.db.add_row("任务", {"标题": "跨月", "开始": "2026-12-30",
                                       "结束": "2027-01-02"})
        plan = self.db.preview_calendar_move("任务", rid, "开始", "2027-01-05",
                                             "结束", shift_end=True)
        self.assertEqual((plan["end_from"], plan["end_to"]),
                         ("2027-01-02", "2027-01-08"))
        self.db.calendar_move("任务", rid, "开始", "2027-01-05",
                              "结束", shift_end=True)
        row = self.db.get_row("任务", rid)
        self.assertEqual((row["开始"], row["结束"]), ("2027-01-05", "2027-01-08"))
        self.db.undo_last(confirmed=True)  # 一次 undo 两字段都恢复
        row = self.db.get_row("任务", rid)
        self.assertEqual((row["开始"], row["结束"]), ("2026-12-30", "2027-01-02"))
        # 不带 --shift-end 时结束日期不变
        self.db.calendar_move("任务", rid, "开始", "2026-12-31", "结束")
        row = self.db.get_row("任务", rid)
        self.assertEqual((row["开始"], row["结束"]), ("2026-12-31", "2027-01-02"))

    def test_move_same_day_noop_no_history(self):
        rid = self.db.add_row("任务", {"标题": "a", "开始": "2026-12-15",
                                       "结束": "2026-12-17"})
        hist = len(self.db.history())
        r = self.db.calendar_move("任务", rid, "开始", "2026-12-15",
                                  "结束", shift_end=True)
        self.assertFalse(r["changed"])
        self.assertEqual(len(self.db.history()), hist)

    def test_move_illegal_inputs_not_written(self):
        rid = self.db.add_row("任务", {"标题": "a", "开始": "2026-12-15"})
        hist = len(self.db.history())
        for fn in (lambda: self.db.calendar_move("任务", rid, "开始", "2026-13-01"),
                   lambda: self.db.calendar_move("任务", rid, "开始", "明天"),
                   lambda: self.db.calendar_move("任务", 9999, "开始", "2026-12-20"),
                   lambda: self.db.calendar_move("任务", rid, "标题", "2026-12-20"),
                   lambda: self.db.calendar_move("任务", rid, "开始", "2026-12-20",
                                                 shift_end=True)):
            with self.assertRaises((ValueError, KeyError)):
                fn()
        self.assertEqual(self.db.get_row("任务", rid)["开始"], "2026-12-15")
        self.assertEqual(len(self.db.history()), hist)

    def test_move_shift_end_invalid_range_rejected(self):
        rid = self.db.add_row("任务", {"标题": "坏区间", "开始": "2026-12-10",
                                       "结束": "2026-12-05"})
        with self.assertRaises(ValueError):
            self.db.calendar_move("任务", rid, "开始", "2026-12-12",
                                  "结束", shift_end=True)
        self.assertEqual(self.db.get_row("任务", rid)["开始"], "2026-12-10")

    def test_calendar_view_readonly_hash_unchanged(self):
        self.db.add_row("任务", {"标题": "a", "开始": "2026-12-15",
                                 "结束": "2026-12-17"})
        dump = lambda: json.dumps(self.db.export_json(), ensure_ascii=False,
                                  sort_keys=True)
        before = hashlib.sha256(dump().encode()).hexdigest()
        hist = len(self.db.history())
        v = self.db.calendar_view("任务", "开始", "结束", month="2026-12")
        json.loads(json.dumps(v, ensure_ascii=False))  # JSON 可序列化
        self.assertEqual(hashlib.sha256(dump().encode()).hexdigest(), before)
        self.assertEqual(len(self.db.history()), hist)

    def test_cli_calendar_and_move_preview_then_yes(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "t.db")
            db = Database(path)
            db.create_table("任务", [("标题", "text"), ("开始", "date"),
                                     ("结束", "date")])
            rid = db.add_row("任务", {"标题": "跨月", "开始": "2026-12-30",
                                      "结束": "2027-01-02"})
            db.add_row("任务", {"标题": "无日期"})
            db.close()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli_main(["--db", path, "calendar", "任务",
                                           "--date", "开始", "--end", "结束",
                                           "--month", "2026-12"]), 0)
            text = out.getvalue()
            self.assertIn("2026-12 月视图", text)
            self.assertIn("[2026-12-30→2027-01-02 共4天", text)
            self.assertIn("undated 1 条", text)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli_main(["--db", path, "calendar-move", "任务", str(rid),
                          "--date", "开始", "--to", "2027-01-05",
                          "--end", "结束", "--shift-end"])
            self.assertIn("预览", out.getvalue())
            self.assertIn("'2027-01-02' -> '2027-01-08'", out.getvalue())
            db = Database(path)
            self.assertEqual(db.get_row("任务", rid)["开始"], "2026-12-30")
            db.close()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli_main(["--db", path, "calendar-move", "任务", str(rid),
                          "--date", "开始", "--to", "2027-01-05",
                          "--end", "结束", "--shift-end", "--yes", "--json"])
            self.assertTrue(json.loads(out.getvalue())["executed"])
            db = Database(path)
            row = db.get_row("任务", rid)
            self.assertEqual((row["开始"], row["结束"]),
                             ("2027-01-05", "2027-01-08"))
            db.close()
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(cli_main(["--db", path, "calendar", "任务",
                                           "--date", "标题"]), 2)
            self.assertIn("必须是日期", err.getvalue())

if __name__ == "__main__":
    unittest.main()
