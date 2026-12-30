# 调研：小狗数据库

方法：网络 + GitHub 方向搜索多家对比，只学思路、自己写代码，不复制代码。数据本地 SQLite，无云无账号。

## 搜了谁、每家抽什么、落地了什么

| 对象 | 抽的优点（思路） | 落地 |
|---|---|---|
| Airtable（云端表格数据库，字段类型/多视图/筛选排序） | 类型化字段、视图保存筛选排序 | 6 种字段类型、命名视图、筛选排序 |
| NocoDB（把 SQL 库变智能表格，grid/kanban/gallery/form 视图、公式字段） | 底层真 SQL、公式字段、CSV | 本地 SQLite 真表、公式字段、CSV 导入导出 |
| Baserow（无代码数据库，清爽 grid、字段类型、导入导出） | 非技术用户友好的网格编辑 | tkinter 网格、行编辑对话框、单选下拉 |
| Grist（关系型电子表格，Python 公式、SQLite 每文档） | 公式驱动、单文件 SQLite | 公式字段（安全子集而非任意 Python）、单文件库 |

## 没做什么及理由
- 协同/权限/自动化/API/应用构建器：需服务端，v1 本地单机主线优先
- 看板/日历/画廊视图、关联记录、附件、汇总：长尾功能，先把表格主线做真
- Grist 式任意 Python 公式：安全风险高，改自写解析器只放行四则+字段+4 函数，拒绝注入
- NocoDB 现为 Sustainable Use License、Baserow/Airtable 有付费墙：只学公开功能思路，不复用代码与素材

## 2026-12-23 优化轮广搜（网络热门 + GitHub）
方法：browser.search 多轮，只学公开功能思路、自己写代码，不复制代码/素材；无广告/会员坑照旧排除。

| 对象 | 抽的优点 | 本轮落地 |
|---|---|---|
| Airtable | 分组聚合、多选/评分/网址/邮箱字段、视图筛选排序分组 | group_summary 分组计数+合计/平均/极值；新增 multi/rating/url/email/longtext 字段 |
| NocoDB（GitHub 热门） | 真 SQL 底层、每视图筛选排序分组、group-by 聚合 | 沿用真 SQLite 表；分组汇总+多重排序+分页 |
| Baserow | 清爽网格、行变更历史、CSV/JSON/XML 导入导出 | 操作历史 history + 撤销 undo；JSON 整库导出/导入 |
| Grist | 公式+汇总表、单文件 SQLite、快照 | 公式扩 if/比较/and/or/not/sum/avg/pow/sqrt 等；备份/恢复 |
| Notion 数据库 | 多选/状态、公式、视图即筛选+排序+分组、rollup 汇总思路 | 多选字段、公式条件分支、分组汇总（本地版 rollup 近似） |
| 飞书多维表格 / 维格表 Vika | 表格/看板/日历、字段约束、自动化、操作日志 | 必填/唯一/默认值约束、创建时间/更新时间、操作历史（看板/自动化未做） |
| SeaTable | 多种列类型（多选/评分/网址/邮箱/自动序号/创建修改时间）、复制表、导入预览 | 新字段类型、时间戳、duplicate_table/row、CSV 导入 dry-run 预览 |
| Teable / APITable（GitHub） | Postgres 真表、API-first、流畅网格 | 只学真表与网格思路；本地单机不做服务端 API |
| Mathesar | 给已有 SQL 库套表格 UI、筛选排序查询 | 保持 SQLite 真表可被外部工具打开；integrity_check/vacuum |
| DB Browser for SQLite / SQLiteStudio(Letos) | 搜索记录、CSV/SQL 导入导出、提交/回滚、压缩库 | 全字段搜索+跨表搜索、撤销、备份、vacuum、完整性检查 |
| DBeaver / TablePlus | 高级筛选、安全模式（改前预览确认）、多格式导出 | 批量改/删、删字段/删表/覆盖导入/恢复先 preview 后确认；CLI 默认预览 --yes 执行 |
| PocketBase / Directus / Saltcorn / NocoBase | SQLite 单文件、内置备份恢复、批量操作、审计日志 | backup/restore（校验后确认）、bulk_update/delete、history |
| Supabase 等 BaaS | — | 需云端/服务端，与本地单机定位不符，未学 |

自用探出的旧 bug（本轮修复）：未知筛选/排序字段静默、勾选乱填变「否」、NaN/Inf 入库、
add_field 用保留名 _id 抛原始 sqlite 错误、CSV 导入一半失败留残行、公式单等号分词。

## 2026-12-26 公式文本/日期函数（竞品已搜）
搜了谁：Airtable 公式参考（support.airtable.com 公式函数参考、shareglint/business-automated cheat sheet）。只学函数面思路，自己用递归下降解析器实现，不复制代码、不用 eval。

| 学到什么 | 落地 |
|---|---|
| CONCATENATE 与 & 拼接、TRIM/LEFT/RIGHT/UPPER/LOWER/SUBSTITUTE 文本函数 | concat/concatenate、& 运算符（低于加减、高于比较）、upper/lower/trim/len/left/right/substitute；字符串字面量单/双引号均可 |
| TODAY()/NOW()、DATEADD、DATETIME_DIFF(date1,date2,'days') 整数差、IS_BEFORE、DATESTR | today/now/dateadd（days/months/years，1月31日+1月钳到2月末）/datediff/datetime_diff（第一个减第二个，可负）/is_before/is_after/datestr |
| 日期入参为日期/日期时间文本 | 接受 YYYY-MM-DD 与 YYYY-MM-DD HH:MM[:SS]，非法日期抛 FormulaError 明示不猜 |

没做：Airtable 的时区、REGEX、数组/查找函数、跨表引用——超出本轮，见 README 短板（格式化串 DATETIME_FORMAT 已于同日后续小优化补上，见下）。

## 2026-12-26 datetime_format 格式化串（竞品已搜）
搜了谁：Airtable DATETIME_FORMAT（support.airtable.com 公式参考）。只学 token 面思路，自己实现，不复制代码。

| 学到什么 | 落地 |
|---|---|
| DATETIME_FORMAT(date, '格式串') 用 Moment token：YYYY/YY/MM/M/DD/D/HH/H/hh/h/mm/m/ss/s/A/a，MMM/MMMM 英文月名、ddd/dddd 英文星期，[字面量] 转义，大小写敏感（MM=月、mm=分） | datetime_format(日期,'格式串') 同名同参；长 token 优先匹配防 MMMM/MM 被 M 吃；英文月名/星期硬编码不依赖 locale；非法日期、非字符串格式串、[ 未闭合明示报错不猜；可与 concat/& 组合，validate_formula 认新函数 |

没做：Airtable 的时区函数（SET_TIMEZONE 等）、本地化月名/星期、序数 token（Do 等）——超出本轮，见 README 短板。

## 2026-12-27 跨表 rollup（竞品已搜）
搜了谁：Airtable linked record/lookup/rollup/count 与 Notion relation/rollup 对比（dev.to、resources.rework.com、retailbox-automation.com、rolloutready.com 整理）。只学功能思路，自己实现。
学到：Airtable 三分 lookup（只读拉值）/rollup（聚合）/count（计数），Notion 一个 rollup 覆盖 count/sum/avg/min/max 且不能 rollup 套 rollup；关联是核心，迁移时最易丢。
落地：无真关联字段类型的前提下做按键值匹配的 rollup 查询（count+聚合+lookup 去重值），未匹配/空键/重复键明示。
没做：真 linked-record 字段类型与双向同步、rollup 结果落成字段供公式引用、条件 rollup（按状态过滤聚合）。

## 2026-12-28 重复侦测+合并（竞品已搜，muse 联网核查）
搜了谁：Airtable Dedupe 扩展（support.airtable.com）、business-automated、skillmd CRM Hygiene。只学功能思路，自己实现，不复制代码。

| 学到什么 | 落地 |
|---|---|
| Airtable Dedupe：选表+选字段、多字段须全等才同组；文本 exact/similar/fuzzy 三档；fuzzy 查错别字但易误报；逐组审、合并预览、选主记录其余标删、字段逐个并入主记录 | dedupe 三档模式+多字段全等+逐组报告（id/关键字段/组数/涉及行数）；dedupe-merge 预览选幸存者、逐字段并入、其余删除 |
| business-automated：归一化 LOWER/TRIM 防隐藏差异；合并先于删除；非空字段并入主记录 | similar 归一化（NFKC 全半角/casefold/trim/内部空白折叠）；执行先写幸存者再删其余；幸存者空字段取败者非空值并入 |
| skillmd CRM Hygiene：先出变更清单确认才合并、永不自动合并；先写幸存者再删败者；幸存者选最完整/最近活跃 | dedupe 只报告、dedupe-merge 默认预览 `--yes` 才执行；keep=first/newest/most-complete（默认最完整）；冲突保留幸存者值并明示丢弃值 |

没做：GUI 逐组审界面（本轮 CLI）；fuzzy 语音/拼音匹配与跨表 dedupe；合并一键整批撤销（现有历史逐条 undo 逆序恢复）；fuzzy 为两两比对，大表 O(n²) 慢。

## 2026-12-28 看板 Kanban（竞品已搜，muse 联网核查）
搜了谁：NocoDB Kanban（nocodb.com docs）、Baserow Kanban（baserow.io）、Airtable Kanban（support.airtable.com）、kanbanee.com。只学功能思路，自己实现，不复制代码。

| 学到什么 | 落地 |
|---|---|
| NocoDB：卡片分栈、stacked-by 单选/User/Link 字段、每栈汇总 summarize、拖卡移动、栈内排序 | 按单选字段分列；每列计数+数值合计（--sum）；移卡写回字段（CLI 预览/--yes、GUI 按钮移动，无拖拽、无栈内排序持久化） |
| Baserow：按 Single select 分列、空值进 Uncategorized 列、拖入未分类清值、Customize cards 选卡面字段、单字段分组 | 空值进「未分类」列（始终存在）；移到未分类=清值；--cards 选卡面字段；只支持单字段单选分组 |
| Airtable：stack by 单选/user/linked、卡面字段显隐、空字段不显示、单字段 stacking 不支持多级/公式字段分组 | 卡面空字段不显示；非单选（含公式/多选/文本）分列明示报错；无 user/linked 字段类型故不支持 |
| kanbanee：拖卡写回字段、列=字段选项顺序、列头可汇总数值 | 列顺序=选项定义顺序；列头计数+合计；选项外旧值单列明示不丢卡（竞品未强调，本实现补） |

没做：拖拽移卡与栈内排序持久化、多级分组、日历/画廊视图、看板筛选/搜索联动、卡片封面图。

## 2026-12-29 日历 Calendar（竞品已搜，muse 联网核查）
搜了谁：Airtable calendar view（support.airtable.com、easytechtuts、airtables.net）、NocoDB Calendar（nocodb.com docs）、Baserow calendar（baserow.io）。只学功能思路，自己实现，不复制代码。

| 学到什么 | 落地 |
|---|---|
| Airtable：至少一个 date 字段建日历；付费版可选 end date 成 range 可拖动/拖边改长短、多 date 字段、点 + 建记录自动填日期、拖卡改期写回 date 字段、Customize labels；免费版单 date 字段、range 与多字段要 Team+ | 本地免费全给：`calendar --date 字段 [--end 结束字段]` range 跨天展开标 span；`calendar-move` 改期写回 date 字段可 undo，`--shift-end` 平移保持跨度（对应拖 range 整体移动）；`--cards` 选卡面字段（对应 Customize labels）；非 date 字段明示报错 |
| NocoDB：day/3days/week/2weeks/month/6weeks/year/custom 八种 timescale、拖记录改日期、DateTime 拖时段、月视图装不下 +N more、Customize Record Label 字段显隐排序、date range 付费 | 做 month（默认当月）+ week 两种 timescale；卡面字段可选且空字段不显示；其余 timescale/时段拖拽/+N more 未做（见下） |
| Baserow：月历网格、date/created on/last modified/formula date 字段可用、空 date 不出现在日历、付费功能、月导航 Today、Displayed by 切换字段 | 月网格周一起始含补位天；空日期不进日历但计数 undated 明示（比静默不出现更诚实）；公式字段结果为日期字符串可作日期字段只读看（对应 formula date）；GUI 月导航上月/下月/今天、Displayed by 对应选日期字段下拉 |

没做：拖拽改期/拖边改长短（GUI 按钮改期、CLI calendar-move 代替）、多 date 字段同屏、day/3days/2weeks/6weeks/year/custom timescale 与时段（DateTime 小时格）视图、点 + 建记录自动填日期、created on/last modified 作日期源、月视图 +N more 折叠、公式日期改期写回（只读）；画廊视图仍无。
