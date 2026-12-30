"""小狗数据库 CLI。危险操作默认只预览，加 --yes 才真正执行。"""
import argparse, json, re, sys
from .core import Database, demo_db

def _print(obj):
    print(json.dumps(obj, ensure_ascii=False, indent=2) if not isinstance(obj, list)
          else "\n".join(json.dumps(r, ensure_ascii=False) for r in obj))

def _print_dedupe(r):
    print(f"表 {r['table']} 字段 {','.join(r['fields'])} 模式 {r['mode']}"
          + (f" 阈值 {r['threshold']}" if r["mode"] == "fuzzy" else ""))
    print(f"重复组 {r['group_count']} 组，涉及 {r['row_count']} 行"
          f"（共 {r['total_rows']} 行，键全空跳过 {r['empty_key_rows']} 行）")
    for i, g in enumerate(r["groups"], 1):
        key = " ".join(f"{k}={v!r}" for k, v in g["key"].items())
        extra = (f" 最低两两相似度 {g['min_pair_similarity']}"
                 if "min_pair_similarity" in g else "")
        print(f"组{i}: id={g['row_ids']} {key}{extra}")
        for rec in g["records"]:
            print("  " + json.dumps(rec, ensure_ascii=False))
    print(r["note"])

def _print_dedupe_merge(r):
    head = "已执行合并" if r["executed"] else "预览（未改数据，加 --yes 执行）"
    print(f"{head}：表 {r['table']} 字段 {','.join(r['fields'])} 模式 {r['mode']} "
          f"keep={r['keep']}，{r['group_count']} 组，将删除 {r['delete_count']} 行")
    for i, g in enumerate(r["groups"], 1):
        print(f"组{i}: 幸存者 id={g['survivor_id']}，将删除 id={g['delete_ids']}")
        for name, info in g["fill"].items():
            print(f"  并入 {name}={info['value']!r}（来自 id={info['from_ids']}）")
        for c in g["conflicts"]:
            print(f"  冲突 {c['field']}：保留幸存者值 {c['kept_value']!r}，"
                  f"丢弃 {c['discarded']}")
    if r["formula_fields_excluded"]:
        print(f"公式字段不参与合并写回: {r['formula_fields_excluded']}")
    if r["unique_conflicts"]:
        print(f"唯一约束冲突（执行将被拒绝、不改数据）: {r['unique_conflicts']}")
    print(r["note"])

def _print_kanban(r):
    print(f"看板 {r['table']} 按 {r['stack_field']} 分列"
          f"（卡面：{','.join(r['card_fields']) or '无'}"
          + (f"；汇总：{r['sum_field']}" if r["sum_field"] else "") + "）"
          f" 共 {r['total_cards']} 张")
    for c in r["columns"]:
        extra = "（选项外旧值）" if c["kind"] == "unknown" else ""
        line = f"[{c['title']}]{extra} {c['count']} 张"
        if r["sum_field"]:
            line += (f" · {r['sum_field']}合计 "
                     f"{c['sum'] if c['sum'] is not None else '—'}"
                     f"（计入 {c['sum_count']}，跳过非数值 {c['sum_skipped']}，"
                     f"空 {c['sum_empty']}）")
        print(line)
        if not c["cards"]:
            print("  （空）")
        for card in c["cards"]:
            face = " ".join(f"{k}={v}" for k, v in card["fields"].items())
            print(f"  #{card['id']}" + (f" {face}" if face else ""))
    print(r["note"])

def _print_calendar(r):
    title = (f"日历 {r['table']} 按 {r['date_field']}"
             + (f"~{r['end_field']}" if r["end_field"] else "")
             + (f" · {r['month']} 月视图" if r["view"] == "month"
                else f" · 周视图 {r['range_start']}~{r['range_end']}")
             + f"（卡面：{','.join(r['card_fields']) or '无'}）"
             f" 共 {r['total_records']} 条，落位 {r['placed_count']} 条")
    print(title)
    print("周一 周二 周三 周四 周五 周六 周日（周一起始）")
    for day in r["days"]:
        marks = ("（补位）" if day["out_of_month"] else "") \
            + ("（今天）" if day["is_today"] else "")
        print(f"{day['date']} 周{'一二三四五六日'[day['weekday']]}{marks} "
              f"{day['count']} 条")
        for card in day["cards"]:
            face = " ".join(f"{k}={v}" for k, v in card["fields"].items())
            span = (f" [{card['start']}→{card['end']} 共{card['span_days']}天"
                    + ("" if card["is_start"] else "，续") + "]"
                    if card["is_range"] else "")
            print(f"  #{card['id']}" + (f" {face}" if face else "") + span)
    print(f"无日期 undated {r['undated_count']} 条 id={r['undated_ids']}；"
          f"坏日期 invalid {r['invalid_count']} 条 id={r['invalid_ids']}；"
          f"坏区间 invalid_range（end<start）{r['invalid_range_count']} 条 "
          f"id={r['invalid_range_ids']}；显示期外 {r['outside_count']} 条 "
          f"id={r['outside_ids']}")
    print(r["note"])

def _print_calendar_move(r):
    end_part = ""
    if r["end_field"]:
        end_part = (f"；{r['end_field']} {r['end_from']!r} -> {r['end_to']!r}"
                    + ("（平移保持跨度）" if r["shift_end"] else "（不变）"))
    if r["executed"]:
        print(f"已改期：{r['table']} #{r['row_id']} {r['date_field']} "
              f"{r['from']!r} -> {r['to']!r}{end_part}（{r['note']}）")
    else:
        print(f"预览（未改数据，加 --yes 执行）：{r['table']} #{r['row_id']} "
              f"{r['date_field']} {r['from']!r} -> {r['to']!r}{end_part}")

def parse_filters(items):
    """--filter 字段=值 / 字段>=值 / 字段!=值 / 字段~包含 / 字段^开头 可重复。"""
    out = []
    for it in items or []:
        m = re.match(r"^(.+?)(>=|<=|!=|>|<|=|~|\^)(.*)$", it)
        if not m:
            raise ValueError(f"筛选格式应为 字段=值 等: {it}")
        field, sym, value = m.groups()
        op = {"=": "eq", "!=": "ne", ">": "gt", "<": "lt", ">=": "gte", "<=": "lte",
              "~": "contains", "^": "starts_with"}[sym]
        out.append({"field": field.strip(), "op": op, "value": value})
    return out

def parse_sort(s):
    if not s:
        return None
    out = []
    for part in s.split(","):
        bits = part.strip().split(":")
        out.append((bits[0], bits[1] if len(bits) > 1 else "asc"))
    return out[0] if len(out) == 1 else out

def build_parser():
    p = argparse.ArgumentParser(prog="puppy-db", description="小狗数据库（本地 SQLite，无广告）")
    p.add_argument("--db", default="puppy.db", help="SQLite 文件路径")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("demo", help="内存演示")
    sub.add_parser("tables", help="列出表格")
    a = sub.add_parser("fields"); a.add_argument("table")
    a = sub.add_parser("add", help='加一行 JSON'); a.add_argument("table"); a.add_argument("json")
    a = sub.add_parser("update"); a.add_argument("table"); a.add_argument("id", type=int); a.add_argument("json")
    a = sub.add_parser("delete", help="删行（需 --yes）")
    a.add_argument("table"); a.add_argument("id", type=int); a.add_argument("--yes", action="store_true")
    a = sub.add_parser("duplicate-row"); a.add_argument("table"); a.add_argument("id", type=int)
    a = sub.add_parser("list"); a.add_argument("table")
    a.add_argument("--filter", action="append", default=[], help="字段=值/>=/!=/~/^ 可重复")
    a.add_argument("--sort", default="", help="字段:desc,字段2:asc 多重排序")
    a.add_argument("--search", default="", help="全字段关键词")
    a.add_argument("--limit", type=int, default=None); a.add_argument("--offset", type=int, default=0)
    a = sub.add_parser("search-all"); a.add_argument("keyword")
    a = sub.add_parser("stats"); a.add_argument("table")
    a = sub.add_parser("rollup", help="跨表汇总：本表键 另一表 另一表键 [数值字段]")
    a.add_argument("table"); a.add_argument("key_field")
    a.add_argument("other_table"); a.add_argument("other_key_field")
    a.add_argument("value_field", nargs="?", default=None)
    a = sub.add_parser("group", help="分组汇总"); a.add_argument("table"); a.add_argument("group_field")
    a.add_argument("value_field", nargs="?", default=None)
    a = sub.add_parser("kanban", help="看板：按单选字段分列（只读）")
    a.add_argument("table"); a.add_argument("--stack", required=True, help="单选分列字段")
    a.add_argument("--cards", default="", help="卡面字段1,字段2（默认除分列外前4个）")
    a.add_argument("--sum", dest="sum_field", default=None, help="每列合计的数值字段")
    a.add_argument("--json", action="store_true")
    a = sub.add_parser("kanban-move", help="移卡写回单选字段（默认预览，--yes 执行，可 undo）")
    a.add_argument("table"); a.add_argument("id", type=int)
    a.add_argument("--stack", required=True, help="单选分列字段")
    g = a.add_mutually_exclusive_group(required=True)
    g.add_argument("--to", default=None, help="目标选项")
    g.add_argument("--to-uncategorized", action="store_true", help="移到未分类（清值）")
    a.add_argument("--yes", action="store_true"); a.add_argument("--json", action="store_true")
    a = sub.add_parser("calendar", help="日历：按日期字段月/周视图（只读）")
    a.add_argument("table"); a.add_argument("--date", required=True, help="日期字段")
    a.add_argument("--end", dest="end_field", default=None, help="结束日期字段（跨天展开）")
    a.add_argument("--month", default=None, help="YYYY-MM（默认当月）")
    a.add_argument("--week", default=None, help="YYYY-MM-DD 显示含该日的一周")
    a.add_argument("--cards", default="", help="卡面字段1,字段2（默认除日期外前4个）")
    a.add_argument("--json", action="store_true")
    a = sub.add_parser("calendar-move", help="改期写回日期字段（默认预览，--yes 执行，可 undo）")
    a.add_argument("table"); a.add_argument("id", type=int)
    a.add_argument("--date", required=True, help="日期字段")
    a.add_argument("--to", required=True, help="目标日期 YYYY-MM-DD")
    a.add_argument("--end", dest="end_field", default=None, help="结束日期字段")
    a.add_argument("--shift-end", action="store_true",
                   help="结束日期按相同天数平移保持跨度（需 --end）")
    a.add_argument("--yes", action="store_true"); a.add_argument("--json", action="store_true")
    a = sub.add_parser("create-table", help="字段格式 名称:text,价格:number")
    a.add_argument("table"); a.add_argument("spec")
    a = sub.add_parser("add-field"); a.add_argument("table"); a.add_argument("name"); a.add_argument("type")
    a.add_argument("--options", default="", help="单选/多选选项，逗号分隔")
    a.add_argument("--formula", default=""); a.add_argument("--required", action="store_true")
    a.add_argument("--unique", action="store_true")
    a = sub.add_parser("delete-field", help="删字段（默认预览，--yes 执行）")
    a.add_argument("table"); a.add_argument("name"); a.add_argument("--yes", action="store_true")
    a = sub.add_parser("rename-table"); a.add_argument("old"); a.add_argument("new")
    a.add_argument("--yes", action="store_true")
    a = sub.add_parser("rename-field"); a.add_argument("table"); a.add_argument("old"); a.add_argument("new")
    a.add_argument("--yes", action="store_true")
    a = sub.add_parser("duplicate-table"); a.add_argument("table"); a.add_argument("new")
    a.add_argument("--no-data", action="store_true")
    a = sub.add_parser("drop-table", help="删表（默认预览，--yes 执行）")
    a.add_argument("table"); a.add_argument("--yes", action="store_true")
    a = sub.add_parser("bulk-delete", help="批量删（默认预览，--yes 执行）")
    a.add_argument("table"); a.add_argument("--filter", action="append", default=[])
    a.add_argument("--search", default=""); a.add_argument("--yes", action="store_true")
    a = sub.add_parser("bulk-update", help="批量改（默认预览，--yes 执行）")
    a.add_argument("table"); a.add_argument("json")
    a.add_argument("--filter", action="append", default=[])
    a.add_argument("--search", default=""); a.add_argument("--yes", action="store_true")
    a = sub.add_parser("dedupe", help="重复侦测（只报告不改数据）")
    a.add_argument("table"); a.add_argument("--fields", required=True,
                   help="字段1,字段2 多字段须全等才同组")
    a.add_argument("--mode", choices=["exact", "similar", "fuzzy"], default="exact")
    a.add_argument("--threshold", type=float, default=0.85,
                   help="fuzzy 相似度阈值（默认 0.85 保守，易误报）")
    a.add_argument("--json", action="store_true")
    a = sub.add_parser("dedupe-merge", help="合并重复（默认预览，--yes 执行）")
    a.add_argument("table"); a.add_argument("--fields", required=True)
    a.add_argument("--mode", choices=["exact", "similar", "fuzzy"], default="exact")
    a.add_argument("--threshold", type=float, default=0.85)
    a.add_argument("--keep", choices=["first", "newest", "most-complete"],
                   default="most-complete", help="幸存者策略（默认最完整）")
    a.add_argument("--yes", action="store_true"); a.add_argument("--json", action="store_true")
    a = sub.add_parser("export-csv"); a.add_argument("table"); a.add_argument("output")
    a = sub.add_parser("import-csv"); a.add_argument("table"); a.add_argument("input")
    a.add_argument("--dry-run", action="store_true", help="只预览不导入")
    a = sub.add_parser("export-json"); a.add_argument("output"); a.add_argument("--table", default=None)
    a = sub.add_parser("import-json"); a.add_argument("input")
    a.add_argument("--mode", choices=["skip", "append", "replace"], default="skip")
    a.add_argument("--dry-run", action="store_true"); a.add_argument("--yes", action="store_true")
    a = sub.add_parser("backup"); a.add_argument("output"); a.add_argument("--overwrite", action="store_true")
    a = sub.add_parser("restore", help="恢复备份覆盖当前库（需 --yes）")
    a.add_argument("input"); a.add_argument("--yes", action="store_true")
    sub.add_parser("history"); sub.add_parser("check")
    a = sub.add_parser("undo", help="撤销最近行操作（默认预览，--yes 执行）")
    a.add_argument("--yes", action="store_true")
    a = sub.add_parser("views"); a.add_argument("table", nargs="?", default=None)
    a = sub.add_parser("apply-view"); a.add_argument("name")
    return p

def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.cmd in ("demo", None):
            db = demo_db()
            print("== 全部商品（含公式）=="); _print(db.list_rows("商品"))
            print("== 分组汇总：按状态合计总价 =="); _print(db.group_summary("商品", "状态", "总价"))
            print("== 搜索 热销 =="); _print(db.list_rows("商品", search="热销"))
            db.close(); return 0
        db = Database(args.db)
        try:
            c = args.cmd
            if c == "tables":
                for t in db.list_tables(): print(t)
            elif c == "fields": _print(db.list_fields(args.table))
            elif c == "add": print(f"已添加，行 id={db.add_row(args.table, json.loads(args.json))}")
            elif c == "update":
                db.update_row(args.table, args.id, json.loads(args.json)); print("已更新")
            elif c == "delete":
                if not args.yes:
                    _print(db.get_row(args.table, args.id)); print("预览：将删除上面这行，加 --yes 执行")
                else:
                    db.delete_row(args.table, args.id, confirmed=True); print("已删除（可 undo 撤销）")
            elif c == "duplicate-row":
                print(f"已复制，新行 id={db.duplicate_row(args.table, args.id)}")
            elif c == "list":
                _print(db.list_rows(args.table, parse_filters(args.filter),
                                    parse_sort(args.sort), search=args.search or None,
                                    limit=args.limit, offset=args.offset))
            elif c == "search-all": _print(db.search_all(args.keyword))
            elif c == "stats": _print(db.table_stats(args.table))
            elif c == "rollup":
                _print(db.rollup(args.table, args.key_field, args.other_table,
                                 args.other_key_field, args.value_field))
            elif c == "group": _print(db.group_summary(args.table, args.group_field, args.value_field))
            elif c == "kanban":
                r = db.kanban_board(args.table, args.stack,
                                    args.cards or None, args.sum_field)
                _print(r) if args.json else _print_kanban(r)
            elif c == "kanban-move":
                target = None if args.to_uncategorized else args.to
                if args.yes:
                    r = db.kanban_move(args.table, args.id, args.stack, target)
                else:
                    r = db.preview_kanban_move(args.table, args.id, args.stack, target)
                if args.json:
                    _print(r)
                elif r["executed"]:
                    print(f"已移卡：{args.table} #{args.id} {args.stack} "
                          f"{r['from']!r} -> {r['to']!r}（{r['note']}）")
                else:
                    print(f"预览（未改数据，加 --yes 执行）：{args.table} #{args.id} "
                          f"{args.stack} {r['from']!r} -> {r['to']!r}")
            elif c == "calendar":
                r = db.calendar_view(args.table, args.date, args.end_field,
                                     month=args.month, week=args.week,
                                     card_fields=args.cards or None)
                _print(r) if args.json else _print_calendar(r)
            elif c == "calendar-move":
                if args.yes:
                    r = db.calendar_move(args.table, args.id, args.date, args.to,
                                         args.end_field, args.shift_end)
                else:
                    r = db.preview_calendar_move(args.table, args.id, args.date,
                                                 args.to, args.end_field,
                                                 args.shift_end)
                _print(r) if args.json else _print_calendar_move(r)
            elif c == "create-table":
                fields = []
                for part in args.spec.split(","):
                    n, t = part.strip().split(":"); fields.append((n.strip(), t.strip()))
                db.create_table(args.table, fields); print(f"已建表 {args.table}")
            elif c == "add-field":
                db.add_field(args.table, args.name, args.type,
                             options=[x for x in args.options.split(",") if x] or None,
                             formula=args.formula, required=args.required, unique=args.unique)
                print("已加字段")
            elif c == "delete-field":
                _print(db.preview_delete_field(args.table, args.name))
                if args.yes:
                    db.delete_field(args.table, args.name, confirmed=True); print("已删字段")
                else: print("预览：加 --yes 执行")
            elif c == "rename-table":
                if args.yes: db.rename_table(args.old, args.new, confirmed=True); print("已重命名")
                else: print(f"预览：{args.old} -> {args.new}，加 --yes 执行")
            elif c == "rename-field":
                if args.yes:
                    db.rename_field(args.table, args.old, args.new, confirmed=True); print("已重命名")
                else: print(f"预览：{args.table}.{args.old} -> {args.new}，加 --yes 执行")
            elif c == "duplicate-table":
                _print(db.duplicate_table(args.table, args.new, include_data=not args.no_data))
            elif c == "drop-table":
                _print(db.preview_drop_table(args.table))
                if args.yes: db.drop_table(args.table, confirmed=True); print("已删表")
                else: print("预览：加 --yes 执行")
            elif c == "bulk-delete":
                _print(db.preview_bulk_delete(args.table, parse_filters(args.filter),
                                              args.search or None))
                if args.yes:
                    n = db.bulk_delete(args.table, parse_filters(args.filter),
                                       args.search or None, confirmed=True)
                    print(f"已删除 {n} 行（可逐条 undo）")
                else: print("预览：加 --yes 执行")
            elif c == "bulk-update":
                vals = json.loads(args.json)
                _print(db.preview_bulk_update(args.table, parse_filters(args.filter), vals,
                                              args.search or None))
                if args.yes:
                    n = db.bulk_update(args.table, parse_filters(args.filter), vals,
                                       args.search or None, confirmed=True)
                    print(f"已更新 {n} 行")
                else: print("预览：加 --yes 执行")
            elif c == "dedupe":
                r = db.dedupe(args.table, args.fields, args.mode, args.threshold)
                _print(r) if args.json else _print_dedupe(r)
            elif c == "dedupe-merge":
                if args.yes:
                    r = db.dedupe_merge(args.table, args.fields, args.mode,
                                        args.threshold, keep=args.keep, confirmed=True)
                else:
                    r = db.preview_dedupe_merge(args.table, args.fields, args.mode,
                                                args.threshold, keep=args.keep)
                _print(r) if args.json else _print_dedupe_merge(r)
            elif c == "export-csv":
                db.export_csv(args.table, args.output); print(f"已导出: {args.output}")
            elif c == "import-csv":
                r = db.import_csv(args.table, path=args.input, dry_run=args.dry_run)
                _print(r) if args.dry_run else print(f"已导入 {r} 行到 {args.table}")
            elif c == "export-json":
                db.export_json(args.table, args.output); print(f"已导出: {args.output}")
            elif c == "import-json":
                _print(db.import_json(path=args.input, mode=args.mode,
                                      dry_run=args.dry_run, confirmed=args.yes))
            elif c == "backup": print(f"已备份: {db.backup(args.output, overwrite=args.overwrite)}")
            elif c == "restore":
                if not args.yes: print("预览：恢复将覆盖当前库，加 --yes 执行")
                else: _print(db.restore(args.input, confirmed=True))
            elif c == "history": _print(db.history())
            elif c == "undo":
                _print(db.preview_undo())
                if args.yes: _print(db.undo_last(confirmed=True))
                else: print("预览：加 --yes 执行撤销")
            elif c == "check": _print(db.integrity_check())
            elif c == "views": _print(db.list_views(args.table))
            elif c == "apply-view": _print(db.apply_view(args.name))
        finally:
            db.close()
    except (ValueError, KeyError, PermissionError, FileNotFoundError, FileExistsError) as e:
        print(f"错误: {e}", file=sys.stderr); return 2
    return 0

if __name__ == "__main__":
    sys.exit(main())
