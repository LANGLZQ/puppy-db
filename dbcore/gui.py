"""小狗数据库 GUI：网格/增删改/搜索筛选/表头排序/分组汇总/复制行/撤销/CSV+JSON/备份。
删除等危险操作需确认。中文清爽配色，无广告无会员。"""
import tkinter as tk
from datetime import date
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
from .core import Database, FIELD_TYPES, demo_db

BG, ACCENT = "#f4f8fc", "#2f7fd0"
DB_PATH = Path.home() / ".puppy-db" / "puppy.db"

class DbApp:
    def __init__(self, root, db=None):
        self.root = root; root.title("小狗数据库"); root.geometry("1080x680")
        root.configure(bg=BG)
        if db is None:
            DB_PATH.parent.mkdir(parents=True, exist_ok=True)
            db = Database(str(DB_PATH))
            if not db.list_tables():  # 首次打开给一张演示表
                demo = demo_db(); demo.close()
                db.create_table("商品", [("名称", "text"), ("单价", "number"), ("数量", "number"),
                                         ("状态", "select", {"options": ["在售", "下架"]}),
                                         ("总价", "formula", {"formula": "{单价} * {数量}"})])
                db.add_row("商品", {"名称": "苹果", "单价": 5, "数量": 10, "状态": "在售"})
        self.db = db; self.current = None; self.sort = None
        bar = tk.Frame(root, bg=BG); bar.pack(fill="x", padx=8, pady=6)
        for text, fn in [("新建表格", self.new_table), ("删除表格", self.drop_table),
                         ("新增行", self.add_row), ("编辑选中行", self.edit_row),
                         ("复制行", self.duplicate_row), ("删除选中行", self.delete_row),
                         ("分组汇总", self.group_summary), ("看板", self.open_kanban),
                         ("日历", self.open_calendar),
                         ("撤销", self.undo),
                         ("导入 CSV", self.import_csv), ("导出 CSV", self.export_csv),
                         ("导出 JSON", self.export_json), ("备份", self.backup),
                         ("刷新", self.refresh)]:
            tk.Button(bar, text=text, command=fn, bg="white", relief="groove",
                      activebackground="#dbeafe").pack(side="left", padx=3)
        tk.Label(bar, text="搜索/筛选 字段=值：", bg=BG).pack(side="left", padx=(14, 2))
        self.filter_var = tk.StringVar()
        ent = tk.Entry(bar, textvariable=self.filter_var, width=18); ent.pack(side="left")
        ent.bind("<Return>", lambda e: self.refresh())
        tk.Button(bar, text="筛选", command=self.refresh, bg="white", relief="groove").pack(side="left", padx=3)
        body = tk.Frame(root, bg=BG); body.pack(fill="both", expand=True)
        left = tk.Frame(body, bg="white", width=180); left.pack(side="left", fill="y", padx=6, pady=6)
        tk.Label(left, text="表格", bg="white", fg=ACCENT, font=("", 11, "bold")).pack(pady=6)
        self.table_list = tk.Listbox(left, bg="white", relief="flat")
        self.table_list.pack(fill="both", expand=True, padx=6, pady=6)
        self.table_list.bind("<<ListboxSelect>>", lambda e: self.on_select_table())
        self.tree = ttk.Treeview(body, show="headings")
        self.tree.bind("<Double-1>", lambda e: self.edit_row())
        self.tree.pack(side="left", fill="both", expand=True, padx=6, pady=6)
        self.status = tk.Label(root, text="就绪", bg=BG, fg="#445", anchor="w")
        self.status.pack(fill="x", padx=8, pady=4)
        self.refresh_tables()

    def refresh_tables(self):
        self.table_list.delete(0, "end")
        for t in self.db.list_tables(): self.table_list.insert("end", t)
        if self.db.list_tables():
            self.current = self.current if self.current in self.db.list_tables() else self.db.list_tables()[0]
            self.refresh()

    def on_select_table(self):
        sel = self.table_list.curselection()
        if sel:
            self.current = self.table_list.get(sel[0]); self.refresh()

    def refresh(self):
        if not self.current: return
        fields = self.db.list_fields(self.current)
        cols = ["_id"] + [f["name"] for f in fields]
        self.tree.config(columns=cols)
        for c in cols:
            label = "ID" if c == "_id" else f"{c}（{FIELD_TYPES.get(next(f['type'] for f in fields if f['name']==c), '')}）"
            self.tree.heading(c, text=label, command=lambda col=c: self.sort_by(col))
            self.tree.column(c, width=130)
        for item in self.tree.get_children(): self.tree.delete(item)
        filters, search = [], None
        fv = self.filter_var.get().strip()
        if "=" in fv:
            k, v = fv.split("=", 1); filters = [{"field": k.strip(), "op": "eq", "value": v.strip()}]
        elif fv:
            search = fv
        try:
            rows = self.db.list_rows(self.current, filters, self.sort, search=search)
        except Exception as e:
            messagebox.showerror("筛选失败", str(e)); return
        for r in rows:
            def disp(v):
                if v is None: return ""
                if isinstance(v, list): return ";".join(str(x) for x in v)
                if v is True: return "是"
                if v is False: return "否"
                return v
            self.tree.insert("", "end", iid=str(r["_id"]),
                             values=[disp(r.get(c, "")) for c in cols])
        self.status.config(text=f"表格 {self.current} · {len(rows)} 行 · 字段 {len(fields)} 个")

    def _row_dialog(self, title, initial=None):
        fields = [f for f in self.db.list_fields(self.current) if f["type"] != "formula"]
        win = tk.Toplevel(self.root); win.title(title); win.configure(bg=BG)
        vars_ = {}
        for i, f in enumerate(fields):
            tk.Label(win, text=f"{f['name']}（{FIELD_TYPES[f['type']]}）", bg=BG).grid(
                row=i, column=0, sticky="e", padx=8, pady=4)
            init = "" if not initial else initial.get(f["name"], "")
            if isinstance(init, list): init = ";".join(str(x) for x in init)
            if init is True: init = "是"
            if init is False: init = "否"
            v = tk.StringVar(value="" if init is None else str(init))
            label_extra = "（多选用;分隔）" if f["type"] == "multi" else ""
            if label_extra:
                tk.Label(win, text=label_extra, bg=BG).grid(row=i, column=2, sticky="w")
            if f["type"] == "select" and f["options"]:
                ttk.Combobox(win, textvariable=v, values=f["options"], width=28).grid(row=i, column=1, padx=8)
            elif f["type"] == "checkbox":
                ttk.Combobox(win, textvariable=v, values=["是", "否"], width=28).grid(row=i, column=1, padx=8)
            else:
                tk.Entry(win, textvariable=v, width=30).grid(row=i, column=1, padx=8)
            vars_[f["name"]] = v
        result = {}
        def ok():
            result.update({k: v.get() for k, v in vars_.items()}); win.destroy()
        tk.Button(win, text="确定", command=ok, bg=ACCENT, fg="white").grid(
            row=len(fields), column=1, pady=10, sticky="e", padx=8)
        win.grab_set(); self.root.wait_window(win)
        return result or None

    def add_row(self):
        if not self.current: return
        values = self._row_dialog("新增行")
        if values:
            try: self.db.add_row(self.current, values); self.refresh()
            except Exception as e: messagebox.showerror("添加失败", str(e))

    def _selected_id(self):
        sel = self.tree.selection()
        return int(sel[0]) if sel else None

    def edit_row(self):
        rid = self._selected_id()
        if rid is None:
            messagebox.showinfo("提示", "先选中一行"); return
        row = next(r for r in self.db.list_rows(self.current) if r["_id"] == rid)
        values = self._row_dialog("编辑行", row)
        if values:
            try: self.db.update_row(self.current, rid, values); self.refresh()
            except Exception as e: messagebox.showerror("保存失败", str(e))

    def delete_row(self):
        rid = self._selected_id()
        if rid is None:
            messagebox.showinfo("提示", "先选中一行"); return
        if messagebox.askyesno("确认删除", f"删除 {self.current} 中 id={rid} 的这一行？此操作不可撤销。"):
            self.db.delete_row(self.current, rid, confirmed=True); self.refresh()

    def new_table(self):
        name = simpledialog.askstring("新建表格", "表格名：", parent=self.root)
        if not name: return
        spec = simpledialog.askstring(
            "字段", "字段格式：名称:类型,名称:类型\n类型：text/longtext/number/date/select/multi/checkbox/rating/url/email\n例：名称:text,价格:number",
            parent=self.root)
        if not spec: return
        try:
            fields = []
            for part in spec.split(","):
                fname, ftype = part.strip().split(":")
                fields.append((fname.strip(), ftype.strip()))
            self.db.create_table(name.strip(), fields)
            self.current = name.strip(); self.refresh_tables()
        except Exception as e:
            messagebox.showerror("建表失败", str(e))

    def sort_by(self, col):
        if col == "_id":
            self.sort = None
        elif self.sort and self.sort[0] == col and self.sort[1] == "asc":
            self.sort = (col, "desc")
        else:
            self.sort = (col, "asc")
        self.refresh()

    def duplicate_row(self):
        rid = self._selected_id()
        if rid is None:
            messagebox.showinfo("提示", "先选中一行"); return
        try:
            self.db.duplicate_row(self.current, rid); self.refresh()
        except Exception as e: messagebox.showerror("复制失败", str(e))

    def drop_table(self):
        if not self.current: return
        info = self.db.preview_drop_table(self.current)
        if messagebox.askyesno("确认删除表格",
                f"删除表格 {self.current}（{info['rows']} 行）？此操作不可撤销。"):
            self.db.drop_table(self.current, confirmed=True)
            self.current = None; self.refresh_tables()

    def group_summary(self):
        if not self.current: return
        fields = self.db.list_fields(self.current)
        group = simpledialog.askstring("分组汇总", "按哪个字段分组？\n可选：" +
            "/".join(f["name"] for f in fields), parent=self.root)
        if not group: return
        nums = [f["name"] for f in fields if f["type"] in ("number", "formula", "rating")]
        value = simpledialog.askstring("分组汇总", "合计哪个数值字段？（可留空）\n可选：" +
            "/".join(nums), parent=self.root)
        try:
            rows = self.db.group_summary(self.current, group.strip(),
                                         value.strip() if value and value.strip() else None)
        except Exception as e:
            messagebox.showerror("汇总失败", str(e)); return
        text = "\n".join(f"{r['group']}：{r['count']} 行" +
                         (f"，合计 {r['sum']}，平均 {r['avg']}" if r["sum"] is not None else "")
                         for r in rows) or "（无数据）"
        messagebox.showinfo(f"分组汇总 · {group}", text)

    def open_kanban(self, stack_field=None):
        """看板窗口：按单选字段分列（Listbox），选中卡片用下方按钮移动
        （写回单选字段，可在主窗口撤销；无拖拽）。返回窗口或 None。"""
        if not self.current: return None
        fields = self.db.list_fields(self.current)
        selects = [f["name"] for f in fields if f["type"] == "select" and f["options"]]
        if not selects:
            messagebox.showinfo("看板", "当前表没有带选项的单选字段，无法分列"); return None
        if stack_field is None:
            stack_field = simpledialog.askstring(
                "看板", "按哪个单选字段分列？\n可选：" + "/".join(selects),
                initialvalue=selects[0], parent=self.root)
            if not stack_field: return None
            stack_field = stack_field.strip()
        sum_field = next((f["name"] for f in fields
                          if f["type"] in ("number", "rating")), None)
        win = tk.Toplevel(self.root)
        win.title(f"看板 · {self.current} · 按 {stack_field}")
        win.geometry("960x560"); win.configure(bg=BG)
        self.kanban_window = win
        cols_frame = tk.Frame(win, bg=BG); cols_frame.pack(fill="both", expand=True, padx=6, pady=6)
        bar = tk.Frame(win, bg=BG); bar.pack(fill="x", padx=8, pady=6)
        tk.Label(bar, text="移动选中卡片到：", bg=BG).pack(side="left")
        target_var = tk.StringVar()
        target_box = ttk.Combobox(bar, textvariable=target_var, state="readonly", width=18)
        target_box.pack(side="left", padx=4)
        state = {"lists": [], "targets": []}  # [(Listbox,[id...])] / [(显示名, 目标值)]

        def render():
            for w in cols_frame.winfo_children(): w.destroy()
            state["lists"] = []
            try:
                board = self.db.kanban_board(self.current, stack_field,
                                             sum_field=sum_field)
            except Exception as e:
                messagebox.showerror("看板失败", str(e), parent=win); win.destroy(); return
            state["targets"] = [(c["title"] if c["kind"] == "option"
                                 else "未分类（清值）", c["key"])
                                for c in board["columns"]
                                if c["kind"] in ("option", "uncategorized")]
            target_box.config(values=[t[0] for t in state["targets"]])
            if target_box.current() < 0:
                target_box.current(0)
            for c in board["columns"]:
                col = tk.Frame(cols_frame, bg="white", relief="groove")
                col.pack(side="left", fill="both", expand=True, padx=4)
                head = f"{c['title']}（{c['count']}）"
                if sum_field and c["sum"] is not None:
                    head += f" · {sum_field}合计 {c['sum']}"
                tk.Label(col, text=head, bg="white", fg=ACCENT,
                         font=("", 11, "bold")).pack(pady=4)
                lb = tk.Listbox(col, bg="white", relief="flat")
                lb.pack(fill="both", expand=True, padx=4, pady=4)
                ids = []
                for card in c["cards"]:
                    face = " ".join(f"{k}={v}" for k, v in card["fields"].items())
                    lb.insert("end", f"#{card['id']} {face}".strip()); ids.append(card["id"])
                state["lists"].append((lb, ids))

        def move():
            picked = None
            for lb, ids in state["lists"]:
                sel = lb.curselection()
                if sel: picked = ids[sel[0]]; break
            if picked is None:
                messagebox.showinfo("看板", "先选中一张卡片", parent=win); return
            idx = target_box.current()
            if idx < 0:
                messagebox.showinfo("看板", "先选目标列", parent=win); return
            target = state["targets"][idx][1]
            try:
                r = self.db.kanban_move(self.current, picked, stack_field, target)
            except Exception as e:
                messagebox.showerror("移动失败", str(e), parent=win); return
            self.status.config(text=f"看板移卡 #{picked} {stack_field} "
                                    f"{r['from']!r} -> {r['to']!r}（可撤销）")
            render(); self.refresh()

        tk.Button(bar, text="移动", command=move, bg=ACCENT, fg="white").pack(side="left", padx=4)
        tk.Button(bar, text="刷新看板", command=render, bg="white",
                  relief="groove").pack(side="left", padx=4)
        render()
        return win

    def open_calendar(self, date_field=None, end_field=None, month=None):
        """日历窗口：选表/日期字段（可带结束字段跨天展开）/月份导航
        （上月/下月/今天），月网格每天列记录标题，选中记录输入日期按钮改期
        （写回日期字段，可在主窗口撤销；无拖拽）。返回窗口或 None。"""
        if not self.current: return None
        def date_fields_of(table):
            return [f["name"] for f in self.db.list_fields(table)
                    if f["type"] in ("date", "formula")]
        if not date_fields_of(self.current):
            messagebox.showinfo("日历", "当前表没有日期字段，无法建日历"
                                "（学 Airtable 须先有 date 字段）"); return None
        today = date.today()
        y, m = (int(month[:4]), int(month[5:7])) if month else (today.year, today.month)
        win = tk.Toplevel(self.root)
        win.title(f"日历 · {self.current}")
        win.geometry("1120x720"); win.configure(bg=BG)
        self.calendar_window = win
        bar = tk.Frame(win, bg=BG); bar.pack(fill="x", padx=8, pady=6)
        tk.Label(bar, text="表：", bg=BG).pack(side="left")
        table_var = tk.StringVar(value=self.current)
        table_box = ttk.Combobox(bar, textvariable=table_var, state="readonly",
                                 values=self.db.list_tables(), width=14)
        table_box.pack(side="left", padx=2)
        tk.Label(bar, text="日期字段：", bg=BG).pack(side="left", padx=(8, 0))
        date_var = tk.StringVar()
        date_box = ttk.Combobox(bar, textvariable=date_var, state="readonly", width=14)
        date_box.pack(side="left", padx=2)
        tk.Label(bar, text="结束字段：", bg=BG).pack(side="left", padx=(8, 0))
        end_var = tk.StringVar(value="（无）")
        end_box = ttk.Combobox(bar, textvariable=end_var, state="readonly", width=14)
        end_box.pack(side="left", padx=2)
        month_label = tk.Label(bar, text="", bg=BG, fg=ACCENT, font=("", 12, "bold"))
        month_label.pack(side="left", padx=12)
        grid = tk.Frame(win, bg=BG); grid.pack(fill="both", expand=True, padx=6, pady=4)
        foot = tk.Frame(win, bg=BG); foot.pack(fill="x", padx=8, pady=6)
        tk.Label(foot, text="选中记录改期到（YYYY-MM-DD）：", bg=BG).pack(side="left")
        to_var = tk.StringVar()
        tk.Entry(foot, textvariable=to_var, width=13).pack(side="left", padx=2)
        shift_var = tk.BooleanVar(value=True)
        tk.Checkbutton(foot, text="平移结束日期保持跨度", variable=shift_var,
                       bg=BG).pack(side="left", padx=4)
        info = tk.Label(win, text="", bg=BG, fg="#445", anchor="w")
        info.pack(fill="x", padx=8, pady=2)
        state = {"ym": [y, m], "lists": []}  # lists: [(Listbox,[id...])]

        def refresh_field_boxes():
            dfs = date_fields_of(table_var.get())
            date_box.config(values=dfs)
            if date_var.get() not in dfs:
                date_var.set(date_field if date_field in dfs
                             else (dfs[0] if dfs else ""))
            end_box.config(values=["（无）"] + dfs)
            if end_var.get() not in ["（无）"] + dfs:
                end_var.set(end_field if end_field in dfs else "（无）")

        def render():
            for w in grid.winfo_children(): w.destroy()
            state["lists"] = []
            yy, mm = state["ym"]
            month_label.config(text=f"{yy} 年 {mm} 月")
            win.title(f"日历 · {table_var.get()} · {yy}-{mm:02d}（无拖拽，按钮改期）")
            if not date_var.get():
                info.config(text="该表没有日期字段，无法建日历"); return
            end_f = None if end_var.get() == "（无）" else end_var.get()
            try:
                view = self.db.calendar_view(table_var.get(), date_var.get(),
                                             end_f, month=f"{yy:04d}-{mm:02d}")
            except Exception as e:
                messagebox.showerror("日历失败", str(e), parent=win); return
            for col, wd in enumerate("一二三四五六日"):
                tk.Label(grid, text=f"周{wd}", bg=BG, fg=ACCENT,
                         font=("", 10, "bold")).grid(row=0, column=col, pady=2)
                grid.columnconfigure(col, weight=1)
            for i, day in enumerate(view["days"]):
                row, col = 1 + i // 7, i % 7
                grid.rowconfigure(row, weight=1)
                cell_bg = "#eef2f7" if day["out_of_month"] else "white"
                cell = tk.Frame(grid, bg=cell_bg, relief="groove")
                cell.grid(row=row, column=col, sticky="nsew", padx=2, pady=2)
                head = day["date"][8:] + ("（今天）" if day["is_today"] else "")
                tk.Label(cell, text=head, bg=cell_bg,
                         fg="#99a" if day["out_of_month"] else ACCENT,
                         font=("", 10, "bold")).pack(anchor="w", padx=4)
                lb = tk.Listbox(cell, bg=cell_bg, relief="flat", height=3,
                                font=("", 9))
                lb.pack(fill="both", expand=True, padx=2, pady=2)
                ids = []
                for card in day["cards"]:
                    face = " ".join(f"{k}={v}" for k, v in card["fields"].items())
                    suffix = "（续）" if card["is_range"] and not card["is_start"] else ""
                    lb.insert("end", f"#{card['id']} {face}{suffix}".strip())
                    ids.append(card["id"])
                state["lists"].append((lb, ids))
            info.config(text=f"共 {view['total_records']} 条，落位 "
                             f"{view['placed_count']} 条；无日期 "
                             f"{view['undated_count']}、坏日期 {view['invalid_count']}、"
                             f"坏区间 {view['invalid_range_count']}（均不进日历）；"
                             "无拖拽，选中记录用下方按钮改期")

        def nav(delta):
            yy, mm = state["ym"]
            mm += delta
            yy, mm = yy + (mm - 1) // 12, (mm - 1) % 12 + 1
            state["ym"] = [yy, mm]; render()

        def go_today():
            state["ym"] = [today.year, today.month]; render()

        def move():
            picked = None
            for lb, ids in state["lists"]:
                sel = lb.curselection()
                if sel: picked = ids[sel[0]]; break
            if picked is None:
                messagebox.showinfo("日历", "先选中一条记录", parent=win); return
            end_f = None if end_var.get() == "（无）" else end_var.get()
            try:
                r = self.db.calendar_move(
                    table_var.get(), picked, date_var.get(), to_var.get().strip(),
                    end_f, bool(shift_var.get() and end_f))
            except Exception as e:
                messagebox.showerror("改期失败", str(e), parent=win); return
            self.status.config(text=f"日历改期 #{picked} {date_var.get()} "
                                    f"{r['from']!r} -> {r['to']!r}（可撤销）")
            render(); self.refresh()

        for text, fn in [("上月", lambda: nav(-1)), ("下月", lambda: nav(1)),
                         ("今天", go_today)]:
            tk.Button(bar, text=text, command=fn, bg="white",
                      relief="groove").pack(side="left", padx=2)
        tk.Button(foot, text="改期", command=move, bg=ACCENT,
                  fg="white").pack(side="left", padx=4)
        tk.Button(foot, text="刷新日历", command=render, bg="white",
                  relief="groove").pack(side="left", padx=4)
        table_box.bind("<<ComboboxSelected>>",
                       lambda e: (refresh_field_boxes(), render()))
        date_box.bind("<<ComboboxSelected>>", lambda e: render())
        end_box.bind("<<ComboboxSelected>>", lambda e: render())
        self.calendar_state = {"state": state, "render": render, "move": move,
                               "nav": nav, "go_today": go_today,
                               "table_var": table_var, "date_var": date_var,
                               "end_var": end_var, "to_var": to_var,
                               "shift_var": shift_var, "info": info}
        refresh_field_boxes()
        if end_field:
            end_var.set(end_field)
        render()
        return win

    def undo(self):
        info = self.db.preview_undo()
        if not info:
            messagebox.showinfo("撤销", "没有可撤销的操作"); return
        if messagebox.askyesno("确认撤销",
                f"撤销 {info['table']} 的 {info['action']}（行 {info['row_id']}）？"):
            try:
                self.db.undo_last(confirmed=True); self.refresh()
            except Exception as e: messagebox.showerror("撤销失败", str(e))

    def export_json(self):
        p = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("JSON", "*.json")])
        if p:
            self.db.export_json(path=p); self.status.config(text=f"已导出整库 JSON {p}")

    def backup(self):
        p = filedialog.asksaveasfilename(defaultextension=".db", filetypes=[("SQLite", "*.db")])
        if p:
            try:
                self.db.backup(p, overwrite=True); self.status.config(text=f"已备份 {p}")
            except Exception as e: messagebox.showerror("备份失败", str(e))

    def import_csv(self):
        p = filedialog.askopenfilename(filetypes=[("CSV", "*.csv")])
        if not p: return
        name = simpledialog.askstring("导入 CSV", "导入到表格（不存在则新建）：",
                                      initialvalue=Path(p).stem, parent=self.root)
        if name:
            try:
                prev = self.db.import_csv(name.strip(), path=p, dry_run=True)
                if prev["errors"]:
                    messagebox.showerror("导入预览",
                        f"{len(prev['errors'])} 行不合法，首个：第{prev['errors'][0]['line']}行 "
                        f"{prev['errors'][0]['error']}"); return
                if not messagebox.askyesno("导入预览",
                        f"将导入 {prev['rows']} 行到 {name.strip()}"
                        f"{'（新建表，类型 '+str(prev['inferred_types'])+'）' if prev['new_table'] else ''}，继续？"):
                    return
                n = self.db.import_csv(name.strip(), path=p)
                self.current = name.strip(); self.refresh_tables()
                self.status.config(text=f"已导入 {n} 行")
            except Exception as e: messagebox.showerror("导入失败", str(e))

    def export_csv(self):
        if not self.current: return
        p = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if p:
            self.db.export_csv(self.current, p); self.status.config(text=f"已导出 {p}")

def create_app(root=None, db=None):
    root = root or tk.Tk(); return DbApp(root, db=db)

def main():
    root = tk.Tk(); DbApp(root); root.mainloop()

if __name__ == "__main__":
    main()
