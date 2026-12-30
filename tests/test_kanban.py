import contextlib, hashlib, io, json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dbcore.core import Database
from dbcore.cli import main as cli_main

def tasks_db():
    db = Database()
    db.create_table("任务", [("标题", "text"),
                             ("状态", "select", {"options": ["待办", "进行中", "已完成"]}),
                             ("金额", "number"), ("备注", "text"), ("负责人", "text")])
    return db

class TestKanban(unittest.TestCase):
    def setUp(self): self.db = tasks_db()
    def tearDown(self): self.db.close()

    def cols(self, board):
        return {c["title"]: c for c in board["columns"]}

    def test_column_order_uncategorized_always_present(self):
        self.db.add_row("任务", {"标题": "a", "状态": "已完成"})
        self.db.add_row("任务", {"标题": "b", "状态": "待办"})
        b = self.db.kanban_board("任务", "状态")
        self.assertEqual([c["title"] for c in b["columns"]],
                         ["待办", "进行中", "已完成", "未分类"])
        self.assertEqual([c["count"] for c in b["columns"]], [1, 0, 1, 0])
        self.assertEqual(b["total_cards"], 2)

    def test_empty_value_uncategorized_and_unknown_legacy_column(self):
        self.db.add_row("任务", {"标题": "无状态"})
        old = self.db.add_row("任务", {"标题": "旧数据", "状态": "待办"})
        self.db.conn.execute("UPDATE 任务 SET 状态='已归档' WHERE _id=?", (old,))
        self.db.conn.commit()
        b = self.db.kanban_board("任务", "状态")
        self.assertEqual([c["title"] for c in b["columns"]],
                         ["待办", "进行中", "已完成", "已归档", "未分类"])
        unknown = self.cols(b)["已归档"]
        self.assertEqual(unknown["kind"], "unknown")
        self.assertEqual([c["id"] for c in unknown["cards"]], [old])
        self.assertEqual(self.cols(b)["未分类"]["count"], 1)

    def test_card_fields_empty_hidden_default_and_explicit(self):
        self.db.add_row("任务", {"标题": "a", "状态": "待办", "负责人": "小明"})
        card = self.cols(self.db.kanban_board("任务", "状态"))["待办"]["cards"][0]
        self.assertEqual(card["fields"], {"标题": "a", "负责人": "小明"})  # 金额/备注空不显示
        b = self.db.kanban_board("任务", "状态", card_fields="备注,标题")
        self.assertEqual(b["card_fields"], ["备注", "标题"])
        self.assertEqual(self.cols(b)["待办"]["cards"][0]["fields"], {"标题": "a"})
        with self.assertRaises(ValueError):
            self.db.kanban_board("任务", "状态", card_fields=["不存在"])

    def test_count_and_sum_skips_non_numeric_and_empty(self):
        self.db.add_row("任务", {"标题": "a", "状态": "待办", "金额": 10, "备注": "x"})
        self.db.add_row("任务", {"标题": "b", "状态": "待办", "金额": 2.5})
        self.db.add_row("任务", {"标题": "c", "状态": "待办"})  # 金额空
        col = self.cols(self.db.kanban_board("任务", "状态", sum_field="金额"))["待办"]
        self.assertEqual((col["count"], col["sum"], col["sum_count"], col["sum_empty"]),
                         (3, 12.5, 2, 1))
        col2 = self.cols(self.db.kanban_board("任务", "状态", sum_field="备注"))["待办"]
        self.assertIsNone(col2["sum"])  # 无数值不编 0
        self.assertEqual((col2["sum_skipped"], col2["sum_empty"]), (1, 2))

    def test_illegal_stack_field_type_and_no_options(self):
        for bad in ("标题", "金额", "不存在"):
            with self.assertRaises(ValueError):
                self.db.kanban_board("任务", bad)
        self.db.create_table("无选项", [("状态", "select")])
        with self.assertRaises(ValueError):
            self.db.kanban_board("无选项", "状态")

    def test_move_writeback_and_undo_restores(self):
        rid = self.db.add_row("任务", {"标题": "a", "状态": "待办"})
        r = self.db.kanban_move("任务", rid, "状态", "进行中")
        self.assertTrue(r["executed"] and r["changed"])
        self.assertEqual(self.db.get_row("任务", rid)["状态"], "进行中")
        self.db.undo_last(confirmed=True)
        self.assertEqual(self.db.get_row("任务", rid)["状态"], "待办")

    def test_move_to_uncategorized_clears_and_required_rejected(self):
        rid = self.db.add_row("任务", {"标题": "a", "状态": "待办"})
        self.db.kanban_move("任务", rid, "状态", None)
        self.assertIsNone(self.db.get_row("任务", rid)["状态"])
        self.db.create_table("必填表", [("状态", "select",
                                         {"options": ["开"], "required": True})])
        rid2 = self.db.add_row("必填表", {"状态": "开"})
        with self.assertRaises(ValueError):
            self.db.kanban_move("必填表", rid2, "状态", None)
        self.assertEqual(self.db.get_row("必填表", rid2)["状态"], "开")

    def test_illegal_target_not_written_and_preview_readonly(self):
        rid = self.db.add_row("任务", {"标题": "a", "状态": "待办"})
        hist = len(self.db.history())
        with self.assertRaises(ValueError):
            self.db.kanban_move("任务", rid, "状态", "不存在的选项")
        plan = self.db.preview_kanban_move("任务", rid, "状态", "已完成")
        self.assertFalse(plan["executed"])
        self.assertEqual(self.db.get_row("任务", rid)["状态"], "待办")
        self.assertEqual(len(self.db.history()), hist)

    def test_move_same_column_noop_no_history(self):
        rid = self.db.add_row("任务", {"标题": "a", "状态": "待办"})
        hist = len(self.db.history())
        r = self.db.kanban_move("任务", rid, "状态", "待办")
        self.assertFalse(r["changed"])
        self.assertEqual(len(self.db.history()), hist)

    def test_board_readonly_hash_unchanged(self):
        self.db.add_row("任务", {"标题": "a", "状态": "待办", "金额": 1})
        dump = lambda: json.dumps(self.db.export_json(), ensure_ascii=False, sort_keys=True)
        before = hashlib.sha256(dump().encode()).hexdigest()
        hist = len(self.db.history())
        self.db.kanban_board("任务", "状态", sum_field="金额")
        self.assertEqual(hashlib.sha256(dump().encode()).hexdigest(), before)
        self.assertEqual(len(self.db.history()), hist)

    def test_json_structure_serializable(self):
        self.db.add_row("任务", {"标题": "a", "状态": "待办", "金额": 3})
        b = json.loads(json.dumps(self.db.kanban_board("任务", "状态", sum_field="金额"),
                                  ensure_ascii=False))
        self.assertEqual(b["stack_field"], "状态")
        self.assertEqual(b["columns"][0]["cards"][0]["fields"]["标题"], "a")
        self.assertIsNone(b["columns"][-1]["key"])  # 未分类 key=None

    def test_cli_kanban_and_move_preview_then_yes(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "t.db")
            db = Database(path)
            db.create_table("任务", [("标题", "text"),
                                     ("状态", "select", {"options": ["待办", "已完成"]}),
                                     ("金额", "number")])
            rid = db.add_row("任务", {"标题": "a", "状态": "待办", "金额": 5})
            db.close()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli_main(["--db", path, "kanban", "任务",
                                           "--stack", "状态", "--sum", "金额"]), 0)
            self.assertIn("[待办] 1 张", out.getvalue())
            self.assertIn("金额合计 5.0", out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli_main(["--db", path, "kanban-move", "任务", str(rid),
                          "--stack", "状态", "--to", "已完成"])
            self.assertIn("预览", out.getvalue())
            db = Database(path)
            self.assertEqual(db.get_row("任务", rid)["状态"], "待办")  # 预览未改
            db.close()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                cli_main(["--db", path, "kanban-move", "任务", str(rid),
                          "--stack", "状态", "--to-uncategorized", "--yes", "--json"])
            self.assertTrue(json.loads(out.getvalue())["executed"])
            db = Database(path)
            self.assertIsNone(db.get_row("任务", rid)["状态"])
            db.close()

if __name__ == "__main__":
    unittest.main()
