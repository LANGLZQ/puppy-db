# 小狗数据库 puppy-db v1.1.0

无广告、无会员、无捆绑。纯标准库 + tkinter，中文界面，数据存本地 SQLite（`~/.puppy-db/puppy.db`）。
学 Airtable/NocoDB/Baserow/Grist/Notion/SeaTable/飞书多维表格/DB Browser 等公开思路，自己实现（详见 RESEARCH.md）。

## 功能
- 11 种字段：文本/长文本/数字/日期/单选/多选/勾选/评分/网址/邮箱/公式；必填/唯一/默认值；行创建/更新时间
- 行增删改复制、类型校验；筛选（eq/ne/contains/starts_with/in/gt/lt/gte/lte/empty/not_empty）
- 全字段搜索、跨表搜索、多重排序、分页；命名视图保存/套用
- 分组汇总（按状态计数、合计/平均/极值）与表格统计（分布/填充率）
- 安全公式：四则/比较/and/or/not/if、`{字段}` 引用（可引用公式、文本/日期字段）、min/max/abs/round/sum/avg/count/pow/sqrt/floor/ceil；自写解析器，**不用 eval**
- 公式文本/日期（学 Airtable）：字符串字面量 `'文本'`/`"文本"`（反斜杠转义）、`concat/concatenate` 与 `&` 拼接、upper/lower/trim/len/left/right/substitute；today()/now()/dateadd(日期,n,'days'|'months'|'years')（月末钳制）/datediff(日期1,日期2,'days') 整数天差（第一个减第二个）/is_before/is_after/datestr/datetime_format(日期,'格式串')（对标 Airtable DATETIME_FORMAT：Moment token YYYY/YY/MM/M/DD/D/HH/H/hh/h/mm/m/ss/s/A/a、MMM/MMMM 英文月名、ddd/dddd 英文星期、[字面量] 转义，大小写敏感）；日期入参 `YYYY-MM-DD` 或 `YYYY-MM-DD HH:MM[:SS]`，非法日期/非字符串格式串明示报错
- CSV 导入（类型推断、dry-run 预览、全量校验不留残行）/导出；JSON 整库导出/导入
- 操作历史 + 撤销最近行操作；复制表、重命名表/字段（同步公式与视图引用）
- 备份/恢复（恢复先校验完整性）、完整性检查；危险操作（删表/删字段/批量改删/覆盖导入/恢复）先预览后确认
- 看板（学 NocoDB/Baserow/Airtable Kanban）：按单选字段分列（列序=选项定义顺序）、空值进未分类列、选项外旧值单列、卡面字段可选且空字段不显示、每列计数+数值合计；移卡写回单选字段可撤销；GUI 看板窗口按钮移动（无拖拽）
- 日历（学 Airtable/NocoDB/Baserow Calendar）：月视图（周一起始、补位天标记）+周视图，按 date 字段落位（公式字段结果为日期字符串也可只读看）；`--end` 结束字段跨天展开标 span，空日期/坏日期/坏区间（end<start）/显示期外分别计数明示不丢不猜，卡面字段可选且空字段不显示；改期写回 date 字段可撤销，`--shift-end` 平移结束日期保持跨度；GUI 日历窗口选表/字段/月份导航+按钮改期（无拖拽）
- 重复侦测+合并（学 Airtable Dedupe）：`dedupe` 三档 exact/similar（归一化）/fuzzy（相似度阈值默认 0.85、易误报）只报告；`dedupe-merge` 先预览（幸存者 first/newest/most-complete、并入非空字段、冲突保留幸存者）`--yes` 才执行，键全空不分组，公式字段不写回

## 用法
```bash
python puppy_db.py                 # 打开 GUI（首次自动建演示商品表）
python puppy_db.py demo            # 内存演示
python puppy_db.py --db my.db tables
python puppy_db.py --db my.db list 商品 --filter '单价>=4' --sort 总价:desc --search 热销
python puppy_db.py --db my.db group 商品 状态 总价
python puppy_db.py --db my.db rollup 客户 名称 订单 客户名 金额  # 跨表 count/合计/lookup
python puppy_db.py --db my.db kanban 任务 --stack 状态 --cards 标题,金额 --sum 金额  # 看板分列
python puppy_db.py --db my.db kanban-move 任务 1 --stack 状态 --to 进行中        # 移卡只预览
python puppy_db.py --db my.db kanban-move 任务 1 --stack 状态 --to-uncategorized --yes  # 移到未分类清值
python puppy_db.py --db my.db calendar 任务 --date 开始 --end 结束 --month 2026-12  # 日历月视图（默认当月）
python puppy_db.py --db my.db calendar 任务 --date 开始 --week 2026-12-16 --json   # 周视图
python puppy_db.py --db my.db calendar-move 任务 1 --date 开始 --to 2027-01-05 --end 结束 --shift-end        # 改期只预览
python puppy_db.py --db my.db calendar-move 任务 1 --date 开始 --to 2027-01-05 --end 结束 --shift-end --yes  # 平移保持跨度
python puppy_db.py --db my.db stats 商品
python puppy_db.py --db my.db bulk-delete 商品 --filter '状态=下架'        # 只预览
python puppy_db.py --db my.db bulk-delete 商品 --filter '状态=下架' --yes  # 真执行
python puppy_db.py --db my.db dedupe 联系人 --fields 姓名,邮箱 --mode similar  # 只报告
python puppy_db.py --db my.db dedupe 联系人 --fields 邮箱 --mode fuzzy --json
python puppy_db.py --db my.db dedupe-merge 联系人 --fields 姓名,邮箱            # 只预览
python puppy_db.py --db my.db dedupe-merge 联系人 --fields 姓名,邮箱 --keep most-complete --yes
python puppy_db.py --db my.db import-csv 新表 in.csv --dry-run
python puppy_db.py --db my.db export-json all.json
python puppy_db.py --db my.db backup bak.db
python puppy_db.py --db my.db undo --yes
python -m unittest discover -s tests -v
python build.py
```

## 诚实短板
- 不是 Airtable/NocoDB：无协同/权限/自动化/API/画廊视图/关联记录/附件（日历视图已补，见下）
- 公式已有文本/日期函数与 datetime_format 格式化串，但无时区、正则、数组/查找函数与跨表引用；datediff 只支持 days 单位；rollup 为按键值匹配的查询（非真关联字段、结果不落字段）
- 撤销只支持行增/改/删（逐条），不支持撤销删表/删字段/批量整批；dedupe 合并同理逐条 undo 逆序恢复，非一键整批
- 看板已补但无拖拽（GUI 按钮移动、CLI kanban-move）、只支持单选单字段分列（无多级/多选/公式/文本分组）、无栈内排序持久化与看板内筛选搜索；画廊视图仍无
- 日历已补但无拖拽改期/拖边改长短（GUI 按钮改期、CLI calendar-move）、无多 date 字段同屏、只有月/周两种 timescale（无 day/3days/2weeks/6weeks/year/custom 与时段小时格视图）、无点 + 建记录自动填日期、created/updated 时间不能作日期源、月视图无 +N more 折叠；公式日期字段只能看不能改期写回（只读）
- dedupe 只有 CLI（无 GUI 逐组审界面）；fuzzy 两两比对大表 O(n²)、短文本易误报需人工核对；无拼音/语音匹配、无跨表 dedupe
- GUI 未在真实 Windows/macOS 设备验证（仅 Linux Xvfb 无头冒烟）
