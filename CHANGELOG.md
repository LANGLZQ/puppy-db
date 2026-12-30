# 更新日志

## 2026-12-26 小优化（不升版，仍 v1.1.0）
- 公式新增文本/日期函数（学 Airtable 公式参考）：字符串字面量（单/双引号、反斜杠转义）、concat/concatenate 与 & 拼接、upper/lower/trim/len/left/right/substitute
- 日期：today()/now()/dateadd（days/months/years，月末钳制）/datediff/datetime_diff（整数天差，第一个减第二个）/is_before/is_after/datestr；非法日期明示报错不猜
- 文本/日期字段可被公式引用；空字段数值语境仍按 0、文本语境按空串，旧数值公式行为不变；公式文本结果可显示/搜索/导出 CSV
- 公式新增 datetime_format(日期, '格式串')（对标 Airtable DATETIME_FORMAT）：Moment token YYYY/YY/MM/M/DD/D/HH/H/hh/h/mm/m/ss/s/A/a、MMM/MMMM 英文月名、ddd/dddd 英文星期、[字面量] 转义，大小写敏感、长 token 优先匹配；非法日期/非字符串格式串明示报错，可与 concat/& 组合

## v1.1.0 - 2026-12-23
- 字段 6→11 种：新增多选/评分/网址/邮箱/长文本；必填/唯一/默认值约束；行创建/更新时间戳（老库自动迁移）
- 查询：全字段搜索+跨表搜索、多重排序、分页、starts_with/in 筛选；分组汇总（计数/合计/平均/极值）与表格统计
- 公式：if/比较/and/or/not、sum/avg/count/pow/sqrt/floor/ceil，公式可引用公式，建字段时校验语法与引用
- 数据安全：操作历史+撤销、复制行/表、重命名表/字段（同步公式与视图引用）、删字段预览
- 批量改/删先预览后确认；CSV 导入类型推断+dry-run 预览+全量校验不留残行
- JSON 整库导出/导入（skip/append/replace，覆盖需确认）、SQLite 备份/恢复（校验+确认）、完整性检查/vacuum
- GUI：搜索、表头点击排序、双击编辑、分组汇总/复制行/撤销/删表/JSON 导出/备份、CSV 导入预览确认
- CLI：新增 stats/group/search-all/bulk-*/backup/restore/undo 等，危险操作默认预览、--yes 执行，错误不再抛 traceback
- 修 bug：未知筛选/排序静默、勾选乱填、NaN/Inf 入库、保留字段名、CSV 残行、公式单等号

## v1.0.0 - 2026-12-22
- 首版：SQLite 本地存储，表格/6 种字段类型/行增删改（校验+删除确认）
- 筛选（9 种操作）+ 排序 + 命名视图保存/套用
- CSV 导入导出往返
- 安全公式（自写解析器，四则+字段引用+min/max/abs/round，无 eval）
- CLI + tkinter GUI；无广告、无会员；纯标准库

## 2026-12-27 小优化（不升版，仍 v1.1.0）
- 跨表汇总 rollup（学 Airtable lookup/rollup/count、Notion relation+rollup）：`rollup(表,键字段,另一表,另一表键字段,数值字段)` + CLI `rollup`，按本表每行挂另一表匹配行，给 count 与 sum/avg/min/max、去重 lookup 值（上限 20 并标 truncated）；空键不匹配、挂不上的另一表行与重复键如实报告，无匹配 sum 留空不编 0。按键值字符串化匹配（非真关联字段类型）。新增 2 测试。

## 2026-12-28 小优化（不升版，仍 v1.1.0）
- 重复记录侦测+合并（学 Airtable Dedupe 扩展、business-automated 归一化、skillmd CRM Hygiene）：`dedupe <表> --fields 字段1,字段2 [--mode exact|similar|fuzzy] [--threshold 0.85] [--json]` 只报告不改数据，多字段全等才同组，键全空不分组；exact 原值全等，similar 归一化（NFKC 全半角/casefold/trim/内部空白折叠），fuzzy 逐字段相似度阈值（默认 0.85 保守、易误报明示）
- `dedupe-merge <表> --fields ... [--keep first|newest|most-complete]` 默认只预览（幸存者/并入非空字段/冲突保留幸存者并明示丢弃值/将删除 id），`--yes` 才执行；先写幸存者再删其余，单事务唯一冲突整批回滚；公式字段不参与写回、多选并集；走现有撤销历史逐条 undo 逆序恢复（非一键整批）。新增 10 测试

## 2026-12-28 小优化·看板（不升版，仍 v1.1.0）
- 看板视图（学 NocoDB/Baserow/Airtable Kanban）：`kanban <表> --stack 单选字段 [--cards 字段1,字段2] [--sum 数值字段] [--json]` 按单选选项定义顺序分列、空值进「未分类」列（始终存在）、选项外旧值单列不丢卡、卡面默认除分列外前 4 字段且空字段不显示、每列计数+数值合计（非数值跳过/空值分别计数，无数值合计留空）；只读不改数据。非单选/无选项字段分列明示报错（不支持文本/多选/公式分组）
- 移卡：`kanban-move <表> <id> --stack 字段 --to 选项|--to-uncategorized` 默认预览、`--yes` 执行（与 bulk 惯例一致），写回单选字段走校验与撤销历史可 undo；非法目标/必填清值先报错不落盘；已在目标列不写不污染历史
- GUI 新增「看板」窗口：分列 Listbox + 选中卡片按钮移动（无拖拽），列头计数+首个数值字段合计，Xvfb 冒烟通过。新增 12 测试

## 2026-12-29 小优化·日历（不升版，仍 v1.1.0）
- 日历视图（学 Airtable/NocoDB/Baserow Calendar，补「无日历画廊视图」短板）：`calendar <表> --date 日期字段 [--end 结束字段] [--month YYYY-MM] [--week YYYY-MM-DD] [--cards 字段1,字段2] [--json]` 默认当月月视图（周一起始、含前后月补位天标 out_of_month），`--week` 显示含该日的一周；给了 `--end` 且 end>=start 时跨天展开到区间内每一天并标 start/end/span_days/is_start/is_end，end<start 明示 invalid_range 计数不展开不猜，空日期不进日历但计数 undated、坏日期计数 invalid、显示期外计数 outside，均带 id 明示；卡面默认除日期/结束字段外前 4 个字段、空字段不显示；只读不改数据。非 date 字段作 --date/--end 明示报错；公式字段结果为日期字符串（如 datestr/dateadd/today）可作日历日期字段只读看，改期写回明示拒绝
- 改期：`calendar-move <表> <id> --date 字段 --to YYYY-MM-DD [--end 字段 --shift-end]` 默认预览（明示旧→新含结束平移结果）、`--yes` 执行，写回走校验与撤销历史可 undo（一次 undo 两字段都恢复）；`--shift-end` 结束日期按相同天数平移保持跨度；非法日期/记录不存在/字段非 date/原区间坏区间平移先报错不落盘；改到同一天不写不污染历史
- GUI 新增「日历」窗口：选表/日期字段/结束字段、月份导航（上月/下月/今天）、月网格每天列记录标题、选中记录输入日期按钮改期（可勾平移结束日期），无拖拽明示，Xvfb 冒烟通过。新增 15 测试
