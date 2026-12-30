import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dbcore.core import Database, demo_db, eval_formula, FormulaError

class TestDb(unittest.TestCase):
    def setUp(self): self.db = demo_db()
    def tearDown(self): self.db.close()
    def test_formula_computed(self):
        rows = {r["名称"]: r for r in self.db.list_rows("商品")}
        self.assertEqual(rows["苹果"]["总价"], 50)
        self.assertEqual(rows["香蕉"]["总价"], 60)
    def test_filter_sort(self):
        rows = self.db.list_rows("商品", [{"field": "状态", "op": "eq", "value": "在售"}],
                                 ("总价", "desc"))
        self.assertEqual([r["名称"] for r in rows], ["香蕉", "苹果"])
        rows = self.db.list_rows("商品", [{"field": "单价", "op": "gt", "value": 2}])
        self.assertEqual(len(rows), 2)
        rows = self.db.list_rows("商品", [{"field": "名称", "op": "contains", "value": "苹"}])
        self.assertEqual(len(rows), 1)
    def test_add_update_delete(self):
        rid = self.db.add_row("商品", {"名称": "梨", "单价": 4, "数量": 5, "状态": "在售"})
        self.db.update_row("商品", rid, {"数量": 6})
        row = [r for r in self.db.list_rows("商品") if r["_id"] == rid][0]
        self.assertEqual(row["总价"], 24)
        with self.assertRaises(PermissionError): self.db.delete_row("商品", rid)
        self.db.delete_row("商品", rid, confirmed=True)
        self.assertEqual(len(self.db.list_rows("商品")), 3)
    def test_validation(self):
        with self.assertRaises(ValueError):
            self.db.add_row("商品", {"名称": "x", "状态": "不存在的状态"})
        with self.assertRaises(ValueError):
            self.db.add_row("商品", {"单价": "不是数字"})
        with self.assertRaises(ValueError):
            self.db.add_row("商品", {"上架日": "2026-13-99"})
        with self.assertRaises(ValueError):
            self.db.add_row("商品", {"没这个字段": 1})
    def test_checkbox_date_types(self):
        rows = {r["名称"]: r for r in self.db.list_rows("商品")}
        self.assertIs(rows["苹果"]["推荐"], True)
        self.assertEqual(rows["苹果"]["上架日"], "2026-12-01")
    def test_view_save_apply(self):
        self.db.save_view("在售视图", "商品",
                          [{"field": "状态", "op": "eq", "value": "在售"}], ("单价", "asc"))
        rows = self.db.apply_view("在售视图")
        self.assertEqual([r["名称"] for r in rows], ["香蕉", "苹果"])
        self.assertEqual(len(self.db.list_views("商品")), 1)
    def test_csv_roundtrip(self):
        text = self.db.export_csv("商品")
        self.assertIn("名称", text); self.assertIn("苹果", text)
        db2 = Database()
        n = db2.import_csv("导入表", text=text)
        self.assertEqual(n, 3)
        self.assertEqual(len(db2.list_rows("导入表")), 3)
        db2.close()
    def test_sqlite_persist(self):
        with tempfile.TemporaryDirectory() as d:
            p = str(Path(d) / "t.db")
            db = demo_db(p); db.close()
            db2 = Database(p)
            self.assertIn("商品", db2.list_tables())
            self.assertEqual(len(db2.list_rows("商品")), 3)
            db2.close()
    def test_formula_safe_eval(self):
        self.assertEqual(eval_formula("{a} * 2 + (3 - 1)", {"a": 10}), 22)
        self.assertEqual(eval_formula("max({a}, {b}) + abs(-5)", {"a": 1, "b": 7}), 12)
        self.assertEqual(eval_formula("-{a} / 4", {"a": 10}), -2.5)
        for bad in ["__import__('os')", "a; drop", "{a} / 0", "eval(1)", "{不存在} + 1"]:
            with self.assertRaises(FormulaError, msg=bad):
                eval_formula(bad, {"a": 1})
    def test_add_field_and_drop_table_confirm(self):
        self.db.add_field("商品", "备注", "text")
        self.assertIn("备注", [f["name"] for f in self.db.list_fields("商品")])
        with self.assertRaises(PermissionError): self.db.drop_table("商品")
        self.db.drop_table("商品", confirmed=True)
        self.assertEqual(self.db.list_tables(), [])
    def test_injection_name_rejected(self):
        with self.assertRaises(ValueError):
            self.db.create_table('x"; DROP TABLE y; --', [("a", "text")])

if __name__ == "__main__":
    unittest.main()

class TestV11(unittest.TestCase):
    def setUp(self): self.db = demo_db()
    def tearDown(self): self.db.close()
    def test_new_field_types(self):
        self.db.create_table("联系人", [("姓名","text",{"required":True,"unique":True}),
            ("邮箱","email"),("主页","url"),("备注","longtext"),
            ("状态","text",{"default":"新"})])
        rid = self.db.add_row("联系人", {"姓名":"小明","邮箱":"a@b.com","主页":"https://example.com"})
        self.assertEqual(self.db.get_row("联系人", rid)["状态"], "新")
        for bad in ({"姓名":"小明"}, {"姓名":"x","邮箱":"nope"},
                    {"姓名":"y","主页":"ftp://x"}, {"邮箱":"a@b.com"}):
            with self.assertRaises(ValueError, msg=str(bad)): self.db.add_row("联系人", bad)
    def test_multi_rating(self):
        rows = {r["名称"]: r for r in self.db.list_rows("商品")}
        self.assertEqual(rows["香蕉"]["标签"], ["热销","新品"])
        self.assertEqual(rows["苹果"]["评分"], 5)
        with self.assertRaises(ValueError): self.db.add_row("商品", {"名称":"x","标签":["不存在"]})
        with self.assertRaises(ValueError): self.db.add_row("商品", {"名称":"x","评分":9})
        self.assertEqual(len(self.db.list_rows("商品",[{"field":"标签","op":"contains","value":"热销"}])), 2)
    def test_strict_validation_bugs_fixed(self):
        for bad in ({"名称":"x","推荐":"随便"}, {"名称":"x","单价":"nan"},
                    {"名称":"x","单价":float("inf")}, {"单价":1}):
            with self.assertRaises(ValueError, msg=str(bad)): self.db.add_row("商品", bad)
        with self.assertRaises(ValueError): self.db.add_field("商品","_id","text")
        with self.assertRaises(ValueError): self.db.list_rows("商品",[{"field":"x","op":"eq","value":1}])
        with self.assertRaises(ValueError): self.db.list_rows("商品",sort=("x","asc"))
    def test_formula_extended(self):
        self.assertEqual(eval_formula("if({a}>=10, {a}*0.9, {a})", {"a":20}), 18)
        self.assertEqual(eval_formula("sum(1,2,3)+avg(2,4)+pow(2,3)+sqrt(9)", {}), 20)
        self.assertEqual(eval_formula(".5+1e2", {}), 100.5)
        self.assertEqual(eval_formula("not({a}=0) and {a}>1", {"a":2}), 1)
        rows = {r["名称"]: r for r in self.db.list_rows("商品")}
        self.assertEqual(rows["香蕉"]["折后价"], 54)  # 公式引用公式
        for bad in ("abs()", "sqrt(-1)", "if(1,2)", "unknownfn(1)"):
            with self.assertRaises(FormulaError, msg=bad): eval_formula(bad, {})
    def test_search_multisort_pagination(self):
        self.assertEqual([r["名称"] for r in self.db.list_rows("商品", search="热销")], ["苹果","香蕉"])
        rows = self.db.list_rows("商品", sort=[("状态","asc"),("单价","desc")])
        self.assertEqual(rows[0]["名称"], "旧货")
        self.assertEqual(len(self.db.list_rows("商品", limit=2, offset=2)), 1)
        self.assertIn("商品", self.db.search_all("苹果"))
        with self.assertRaises(ValueError): self.db.list_rows("商品", limit=-1)
    def test_group_and_stats(self):
        g = {x["group"]: x for x in self.db.group_summary("商品","状态","总价")}
        self.assertEqual((g["在售"]["count"], g["在售"]["sum"]), (2, 110))
        st = self.db.table_stats("商品")
        self.assertEqual(st["columns"]["状态"]["distribution"]["在售"], 2)
        self.assertEqual(st["columns"]["推荐"]["checked"], 1)
    def test_history_undo(self):
        rid = self.db.add_row("商品", {"名称":"梨","单价":4,"数量":1,"状态":"在售"})
        self.db.update_row("商品", rid, {"数量":9})
        self.assertEqual(self.db.preview_undo()["action"], "update")
        with self.assertRaises(PermissionError): self.db.undo_last()
        self.db.undo_last(confirmed=True)
        self.assertEqual(self.db.get_row("商品", rid)["数量"], 1)
        self.db.delete_row("商品", rid, confirmed=True)
        self.db.undo_last(confirmed=True)
        self.assertEqual(self.db.get_row("商品", rid)["名称"], "梨")
        self.assertTrue(self.db.history("商品"))
    def test_duplicate_rename_delete_field(self):
        rid = self.db.duplicate_row("商品", 1)
        self.assertEqual(self.db.get_row("商品", rid)["名称"], "苹果")
        info = self.db.duplicate_table("商品", "商品副本")
        self.assertEqual(info["rows_copied"], 4)
        with self.assertRaises(PermissionError): self.db.rename_field("商品","单价","售价")
        self.db.rename_field("商品","单价","售价",confirmed=True)
        self.assertEqual(self.db.list_rows("商品")[0]["总价"], 50)  # 公式引用同步
        with self.assertRaises(ValueError): self.db.delete_field("商品","售价",confirmed=True)
        self.assertEqual(self.db.preview_delete_field("商品","评分")["non_empty_rows"], 4)
        with self.assertRaises(PermissionError): self.db.delete_field("商品","评分")
        self.db.delete_field("商品","评分",confirmed=True)
        self.assertNotIn("评分", [f["name"] for f in self.db.list_fields("商品")])
    def test_bulk_preview_confirm(self):
        prev = self.db.preview_bulk_delete("商品", [{"field":"状态","op":"eq","value":"下架"}])
        self.assertEqual(prev["count"], 1)
        with self.assertRaises(PermissionError):
            self.db.bulk_delete("商品", [{"field":"状态","op":"eq","value":"下架"}])
        self.assertEqual(self.db.bulk_update("商品",[{"field":"状态","op":"eq","value":"在售"}],
                                             {"推荐":True},confirmed=True), 2)
        self.assertEqual(self.db.bulk_delete("商品",[{"field":"状态","op":"eq","value":"下架"}],
                                             confirmed=True), 1)
    def test_csv_infer_preview_atomic(self):
        prev = self.db.import_csv("新表", text="名称,价格,日期,启用\na,1.5,2026-01-01,是\n",
                                  dry_run=True)
        self.assertEqual(prev["inferred_types"]["价格"], "number")
        self.assertEqual(prev["inferred_types"]["启用"], "checkbox")
        self.assertNotIn("新表", self.db.list_tables())
        n = self.db.import_csv("新表", text="名称,价格,日期,启用\na,1.5,2026-01-01,是\n")
        self.assertEqual(self.db.list_rows("新表")[0]["价格"], 1.5)
        before = len(self.db.list_rows("商品"))
        with self.assertRaises(ValueError):
            self.db.import_csv("商品", text="名称,单价\n好,1\n坏,abc\n")
        self.assertEqual(len(self.db.list_rows("商品")), before)  # 不留残行
        with self.assertRaises(ValueError):
            self.db.import_csv("x", text="a,a\n1,2\n")
    def test_json_backup_restore(self):
        data = self.db.export_json()
        db2 = Database()
        self.assertEqual(db2.import_json(data, dry_run=True)["plan"][0]["action"], "create")
        db2.import_json(data)
        self.assertEqual(len(db2.list_rows("商品")), 3)
        self.assertEqual(db2.import_json(data)["plan"][0]["action"], "skip")
        with self.assertRaises(PermissionError): db2.import_json(data, mode="replace")
        db2.import_json(data, mode="replace", confirmed=True)
        with self.assertRaises(ValueError): db2.import_json({"format":"nope","tables":[]})
        db2.close()
        with tempfile.TemporaryDirectory() as d:
            p = str(Path(d)/"a.db"); bak = str(Path(d)/"bak.db")
            db = demo_db(p); db.backup(bak)
            with self.assertRaises(FileExistsError): db.backup(bak)
            db.add_row("商品", {"名称":"多余","状态":"在售"})
            with self.assertRaises(PermissionError): db.restore(bak)
            db.restore(bak, confirmed=True)
            self.assertEqual(len(db.list_rows("商品")), 3)
            self.assertTrue(db.integrity_check()["ok"]); db.close()
    def test_timestamps_and_view_validation(self):
        r = self.db.list_rows("商品")[0]
        self.assertTrue(r["_created_at"] and r["_updated_at"])
        with self.assertRaises(ValueError):
            self.db.save_view("坏视图","商品",[{"field":"x","op":"eq","value":1}])
        with self.assertRaises(KeyError): self.db.delete_view("不存在", confirmed=True)

class RollupTest(unittest.TestCase):
    """2026-12-27：跨表 rollup（学 Airtable lookup/rollup/count、Notion rollup）。"""
    def setUp(self):
        self.db = Database()
        self.db.create_table("客户", [("名称", "text"), ("城市", "text")])
        self.db.create_table("订单", [("客户名", "text"), ("金额", "number")])
        for n in ("甲", "乙", "丙", "甲"):
            self.db.add_row("客户", {"名称": n})
        for n, v in (("甲", 100), ("甲", 50), ("乙", 30), ("丁", 999), ("", 5)):
            self.db.add_row("订单", {"客户名": n, "金额": v})
    def tearDown(self):
        self.db.close()

    def test_count_sum_lookup_and_unmatched(self):
        r = self.db.rollup("客户", "名称", "订单", "客户名", "金额")
        by_id = {row["_id"]: row for row in r["rows"]}
        self.assertEqual(by_id[1]["count"], 2)
        self.assertEqual(by_id[1]["sum"], 150)
        self.assertEqual(by_id[1]["avg"], 75)
        self.assertEqual(by_id[1]["lookup_values"], [100, 50])
        self.assertEqual(by_id[2]["sum"], 30)
        self.assertEqual(by_id[3]["count"], 0)       # 丙无订单
        self.assertIsNone(by_id[3]["sum"])           # 无值留空不编 0
        self.assertEqual(r["unmatched_other_count"], 1)   # 丁挂不上
        self.assertEqual(r["unmatched_other_sample"][0]["key"], "丁")
        self.assertEqual(r["empty_other_key_rows"], 1)
        self.assertEqual(r["duplicate_keys"], ["甲"])      # 重复键如实报

    def test_count_only_and_bad_fields(self):
        r = self.db.rollup("客户", "名称", "订单", "客户名")
        self.assertEqual(r["rows"][0]["count"], 2)
        self.assertIsNone(r["rows"][0]["sum"])
        self.assertEqual(r["rows"][0]["lookup_values"], [])
        for args in (("客户", "不存在", "订单", "客户名"),
                     ("客户", "名称", "订单", "不存在"),
                     ("客户", "名称", "订单", "客户名", "不存在")):
            with self.assertRaises(ValueError):
                self.db.rollup(*args)
        with self.assertRaises(KeyError):
            self.db.rollup("不存在表", "名称", "订单", "客户名")
