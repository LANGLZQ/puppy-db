import contextlib, io, json, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dbcore.core import Database
from dbcore.cli import main as cli_main

def contacts_db():
    db = Database()
    db.create_table("联系人", [("姓名", "text"), ("邮箱", "email"),
                               ("电话", "text"), ("公司", "text"),
                               ("标签", "multi"),
                               ("名长", "formula", {"formula": "len({姓名})"})])
    return db

class TestDedupe(unittest.TestCase):
    def setUp(self): self.db = contacts_db()
    def tearDown(self): self.db.close()

    def test_exact_multi_field_all_must_match(self):
        a = self.db.add_row("联系人", {"姓名": "张三", "邮箱": "a@x.com"})
        b = self.db.add_row("联系人", {"姓名": "张三", "邮箱": "a@x.com", "电话": "111"})
        self.db.add_row("联系人", {"姓名": "张三", "邮箱": "b@x.com"})  # 邮箱不同不算
        r = self.db.dedupe("联系人", ["姓名", "邮箱"])
        self.assertEqual(r["group_count"], 1)
        self.assertEqual(r["row_count"], 2)
        self.assertEqual(r["groups"][0]["row_ids"], [a, b])
        self.assertEqual(r["groups"][0]["key"], {"姓名": "张三", "邮箱": "a@x.com"})

    def test_similar_normalizes_exact_does_not(self):
        self.db.add_row("联系人", {"姓名": "Alice  Smith", "邮箱": "Alice@X.com"})
        self.db.add_row("联系人", {"姓名": " alice smith ", "邮箱": "alice@x.com"})
        self.db.add_row("联系人", {"姓名": "Ａｌｉｃｅ　Ｓｍｉｔｈ", "邮箱": "ALICE@x.com"})
        self.assertEqual(self.db.dedupe("联系人", ["姓名", "邮箱"], "exact")["group_count"], 0)
        r = self.db.dedupe("联系人", ["姓名", "邮箱"], "similar")
        self.assertEqual(r["group_count"], 1)
        self.assertEqual(r["row_count"], 3)

    def test_fuzzy_typo_hit_and_threshold_miss(self):
        self.db.add_row("联系人", {"姓名": "Alexander", "邮箱": "john@example.com"})
        self.db.add_row("联系人", {"姓名": "Alexandar", "邮箱": "john@exampel.com"})
        self.db.add_row("联系人", {"姓名": "Bob", "邮箱": "bob@example.com"})
        r = self.db.dedupe("联系人", ["邮箱"], "fuzzy")  # 默认阈值 0.85
        self.assertEqual(r["group_count"], 1)
        self.assertEqual(r["row_count"], 2)
        self.assertGreaterEqual(r["groups"][0]["min_pair_similarity"], 0.85)
        self.assertIn("易误报", r["note"])
        strict = self.db.dedupe("联系人", ["邮箱"], "fuzzy", threshold=0.99)
        self.assertEqual(strict["group_count"], 0)

    def test_empty_key_not_grouped(self):
        self.db.add_row("联系人", {"电话": "1"})
        self.db.add_row("联系人", {"电话": "2"})
        self.db.add_row("联系人", {"姓名": "  ", "电话": "3"})
        r = self.db.dedupe("联系人", ["姓名", "邮箱"])
        self.assertEqual(r["group_count"], 0)
        self.assertEqual(r["empty_key_rows"], 3)

    def test_preview_does_not_change_data(self):
        self.db.add_row("联系人", {"姓名": "张三", "邮箱": "a@x.com"})
        self.db.add_row("联系人", {"姓名": "张三", "邮箱": "a@x.com", "电话": "111"})
        before = self.db.list_rows("联系人")
        hist = len(self.db.history(limit=100))
        plan = self.db.preview_dedupe_merge("联系人", ["姓名", "邮箱"], keep="first")
        self.assertFalse(plan["executed"])
        self.assertEqual(plan["groups"][0]["fill"]["电话"]["value"], "111")
        self.assertEqual(self.db.list_rows("联系人"), before)
        self.assertEqual(len(self.db.history(limit=100)), hist)
        with self.assertRaises(PermissionError):
            self.db.dedupe_merge("联系人", ["姓名", "邮箱"])

    def test_merge_yes_fills_conflict_keeps_survivor_and_deletes(self):
        a = self.db.add_row("联系人", {"姓名": "张三", "邮箱": "a@x.com",
                                       "公司": "甲公司", "标签": ["客户"]})
        b = self.db.add_row("联系人", {"姓名": "张三", "邮箱": "a@x.com",
                                       "电话": "111", "公司": "乙公司",
                                       "标签": ["客户", "重要"]})
        plan = self.db.preview_dedupe_merge("联系人", ["姓名", "邮箱"], keep="first")
        g = plan["groups"][0]
        self.assertEqual(g["survivor_id"], a); self.assertEqual(g["delete_ids"], [b])
        self.assertEqual(g["fill"]["电话"], {"value": "111", "from_ids": [b]})
        self.assertEqual(g["fill"]["标签"]["value"], ["客户", "重要"])  # 多选并集
        self.assertEqual(g["conflicts"][0]["field"], "公司")
        self.assertEqual(g["conflicts"][0]["kept_value"], "甲公司")
        self.assertEqual(plan["formula_fields_excluded"], ["名长"])
        self.assertNotIn("名长", g["fill"])
        r = self.db.dedupe_merge("联系人", ["姓名", "邮箱"], keep="first", confirmed=True)
        self.assertTrue(r["executed"]); self.assertEqual(r["deleted_rows"], 1)
        rows = self.db.list_rows("联系人")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["电话"], "111")
        self.assertEqual(rows[0]["公司"], "甲公司")  # 冲突保留幸存者
        self.assertEqual(rows[0]["标签"], ["客户", "重要"])
        self.assertEqual(rows[0]["名长"], 2)  # 公式重算，未写回
        # 撤销历史：逐条 undo 逆序恢复（先恢复被删行，再恢复幸存者）
        self.db.undo_last(confirmed=True)
        self.assertEqual(len(self.db.list_rows("联系人")), 2)
        self.db.undo_last(confirmed=True)
        survivor = [x for x in self.db.list_rows("联系人") if x["_id"] == a][0]
        self.assertIsNone(survivor["电话"])

    def test_keep_strategies(self):
        a = self.db.add_row("联系人", {"姓名": "张三", "邮箱": "a@x.com"})
        b = self.db.add_row("联系人", {"姓名": "张三", "邮箱": "a@x.com",
                                       "电话": "111", "公司": "甲"})
        plan = self.db.preview_dedupe_merge("联系人", ["邮箱"], keep="most-complete")
        self.assertEqual(plan["groups"][0]["survivor_id"], b)
        plan = self.db.preview_dedupe_merge("联系人", ["邮箱"], keep="newest")
        self.assertEqual(plan["groups"][0]["survivor_id"], b)  # 同秒并列取 id 大者
        plan = self.db.preview_dedupe_merge("联系人", ["邮箱"], keep="first")
        self.assertEqual(plan["groups"][0]["survivor_id"], a)

    def test_invalid_field_mode_keep_threshold(self):
        self.db.add_row("联系人", {"姓名": "张三"})
        with self.assertRaises(ValueError): self.db.dedupe("联系人", ["不存在"])
        with self.assertRaises(ValueError): self.db.dedupe("联系人", [])
        with self.assertRaises(ValueError): self.db.dedupe("联系人", ["姓名"], "approx")
        with self.assertRaises(ValueError):
            self.db.dedupe("联系人", ["姓名"], "fuzzy", threshold=1.5)
        with self.assertRaises(ValueError):
            self.db.preview_dedupe_merge("联系人", ["姓名"], keep="random")
        with self.assertRaises(KeyError): self.db.dedupe("没这表", ["姓名"])

    def test_unique_conflict_rolls_back_everything(self):
        db = Database()
        db.create_table("客户", [("姓名", "text"),
                                 ("编号", "text", {"unique": True}),
                                 ("电话", "text")])
        a = db.add_row("客户", {"姓名": "张三"})
        b = db.add_row("客户", {"姓名": "张三", "编号": "U1", "电话": "111"})
        c = db.add_row("客户", {"姓名": "李四", "编号": "U2"})
        # 模拟老数据绕过校验：组外行已占用 U1，合并并入会撞唯一约束
        db.conn.execute('UPDATE "客户" SET "编号"=? WHERE _id=?', ("U1", c))
        db.conn.commit()
        plan = db.preview_dedupe_merge("客户", ["姓名"], keep="first")
        self.assertTrue(plan["unique_conflicts"])
        with self.assertRaises(ValueError):
            db.dedupe_merge("客户", ["姓名"], keep="first", confirmed=True)
        rows = {r["_id"]: r for r in db.list_rows("客户")}
        self.assertEqual(len(rows), 3)  # 不留半成品
        self.assertIsNone(rows[a]["编号"]); self.assertEqual(rows[b]["电话"], "111")
        db.close()

    def test_cli_dedupe_json_and_merge_preview_yes(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "t.db")
            db = Database(path)
            db.create_table("联系人", [("姓名", "text"), ("邮箱", "email"),
                                       ("电话", "text")])
            db.add_row("联系人", {"姓名": "张三", "邮箱": "a@x.com"})
            db.add_row("联系人", {"姓名": "张三", "邮箱": "a@x.com", "电话": "111"})
            db.close()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = cli_main(["--db", path, "dedupe", "联系人",
                               "--fields", "姓名,邮箱", "--json"])
            self.assertEqual(rc, 0)
            self.assertEqual(json.loads(out.getvalue())["group_count"], 1)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = cli_main(["--db", path, "dedupe-merge", "联系人",
                               "--fields", "姓名,邮箱", "--keep", "first"])
            self.assertEqual(rc, 0); self.assertIn("预览", out.getvalue())
            db = Database(path)
            self.assertEqual(len(db.list_rows("联系人")), 2); db.close()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = cli_main(["--db", path, "dedupe-merge", "联系人",
                               "--fields", "姓名,邮箱", "--keep", "first", "--yes"])
            self.assertEqual(rc, 0); self.assertIn("已执行合并", out.getvalue())
            db = Database(path)
            rows = db.list_rows("联系人")
            self.assertEqual(len(rows), 1); self.assertEqual(rows[0]["电话"], "111")
            db.close()
            with contextlib.redirect_stderr(io.StringIO()):
                rc = cli_main(["--db", path, "dedupe", "联系人",
                               "--fields", "不存在字段"])
            self.assertEqual(rc, 2)

if __name__ == "__main__":
    unittest.main()
