"""小狗数据库核心：表格/字段类型/行增删改/筛选排序/视图/CSV+JSON/SQLite/安全公式。
纯标准库。学 Airtable/NocoDB/Baserow/Grist/Notion/SeaTable/飞书多维表格/
Teable/APITable/Mathesar/DB Browser/PocketBase 等的公开功能思路，自己实现，
不复制任何代码或素材。公式用自写递归下降解析器安全求值，绝不 eval 裸跑。
危险写操作（删表/删行/删字段/批量改删/改名/覆盖导入/恢复备份/撤销）需确认，
并提供 preview_* 预览影响范围。"""
from __future__ import annotations
import calendar, csv, difflib, io, json, math, re, sqlite3, unicodedata
from datetime import date, datetime, timedelta
from functools import cmp_to_key
from pathlib import Path
from urllib.parse import urlparse

FIELD_TYPES = {"text": "文本", "longtext": "长文本", "number": "数字", "date": "日期",
               "select": "单选", "multi": "多选", "checkbox": "勾选", "rating": "评分",
               "url": "网址", "email": "邮箱", "formula": "公式"}
_OPS = {"eq", "ne", "contains", "gt", "lt", "gte", "lte", "empty", "not_empty",
        "starts_with", "in"}
_RESERVED = {"_id", "_created_at", "_updated_at"}
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

def _q(name):
    if not name or any(c in str(name) for c in '"\';\n\r\x00'):
        raise ValueError(f"非法名称: {name!r}")
    return '"' + str(name).replace('"', '""') + '"'

def _now():
    return datetime.now().isoformat(timespec="seconds")

def _sqltype(ftype):
    return ("REAL" if ftype in ("number", "formula") else
            "INTEGER" if ftype in ("checkbox", "rating") else "TEXT")

# ---------------- 安全公式 ----------------
# 学 Airtable 公式参考的函数面（CONCATENATE/&、TRIM/LEFT/RIGHT/UPPER/LOWER/
# SUBSTITUTE、TODAY/NOW、DATEADD、DATETIME_DIFF、IS_BEFORE、DATESTR、
# DATETIME_FORMAT 的 Moment 格式 token），
# 自己用递归下降解析器实现，不用 eval、不复制代码。
# 字符串字面量：单引号或双引号均可，如 '你好' / "你好"；反斜杠转义
# \' \" \\ \n \t，其余 \x 按 x 本身。& 为文本拼接（优先级低于加减、高于比较）。
_TOKEN_RE = re.compile(
    r"\s*(?:(?P<num>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)|(?P<field>\{[^}]+\})|"
    r"(?P<name>[A-Za-z_一-鿿][A-Za-z0-9_一-鿿]*)|(?P<op>>=|<=|!=|==|[+\-*/%(),<>=&]))")
# 函数名 -> (最少参数, 最多参数)
_FUNCS = {"min": (1, 99), "max": (1, 99), "abs": (1, 1), "round": (1, 2),
          "sum": (1, 99), "avg": (1, 99), "count": (1, 99), "pow": (2, 2),
          "sqrt": (1, 1), "floor": (1, 1), "ceil": (1, 1), "if": (3, 3),
          "concat": (1, 99), "concatenate": (1, 99), "upper": (1, 1),
          "lower": (1, 1), "trim": (1, 1), "len": (1, 1), "left": (2, 2),
          "right": (2, 2), "substitute": (3, 4),
          "today": (0, 0), "now": (0, 0), "dateadd": (3, 3),
          "datediff": (2, 3), "datetime_diff": (2, 3),
          "is_before": (2, 2), "is_after": (2, 2), "datestr": (1, 1),
          "datetime_format": (2, 2)}

class FormulaError(ValueError):
    pass

def _tokenize(expr):
    toks, i = [], 0
    while i < len(expr):
        if expr[i].isspace():
            i += 1; continue
        if expr[i] in "'\"":  # 字符串字面量（单/双引号，反斜杠转义）
            quote, i, buf = expr[i], i + 1, []
            while i < len(expr) and expr[i] != quote:
                if expr[i] == "\\" and i + 1 < len(expr):
                    esc = expr[i + 1]
                    buf.append({"n": "\n", "t": "\t"}.get(esc, esc)); i += 2
                else:
                    buf.append(expr[i]); i += 1
            if i >= len(expr):
                raise FormulaError("字符串字面量缺少结束引号")
            i += 1; toks.append(("str", "".join(buf))); continue
        m = _TOKEN_RE.match(expr, i)
        if not m:
            raise FormulaError(f"公式里有不认识的字符: {expr[i:]!r}")
        i = m.end()
        if m.group("num") is not None:
            toks.append(("num", float(m.group("num"))))
        elif m.group("field"):
            toks.append(("field", m.group("field")[1:-1].strip()))
        elif m.group("name"):
            toks.append(("name", m.group("name")))
        else:
            toks.append(("op", m.group("op")))
    toks.append(("end", None)); return toks

def _fnum(v, ctx="公式"):
    """转数值：空值按 0（保持旧公式行为），非数字文本明示报错不猜。"""
    if v is None or v == "":
        return 0.0
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise FormulaError(f"{ctx} 需要数字，收到文本: {v!r}")
    if not math.isfinite(f):
        raise FormulaError(f"{ctx} 需要有限数字: {v!r}")
    return f

def _ftext(v):
    """转文本：None/空视空串，整数值数值不带 .0，多选列表用 ; 连接。"""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "是" if v else "否"
    if isinstance(v, (int, float)):
        f = float(v)
        return str(int(f)) if f == int(f) and abs(f) < 1e15 else repr(f)
    if isinstance(v, list):
        return ";".join(_ftext(x) for x in v)
    return str(v)

def _ftruthy(v):
    return bool(v) if isinstance(v, str) else _fnum(v) != 0

_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})"
                      r"(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?$")

def _fdate(v, ctx="日期"):
    """解析 YYYY-MM-DD 或 YYYY-MM-DD HH:MM[:SS]（T 分隔亦可）。
    返回 (datetime, 是否带时间)。非法日期抛 FormulaError，不猜不修正。"""
    if isinstance(v, datetime):
        return v, True
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day), False
    m = _DATE_RE.match(str(v).strip()) if isinstance(v, str) else None
    if not m:
        raise FormulaError(f"{ctx} 需要日期 YYYY-MM-DD 或 YYYY-MM-DD HH:MM[:SS]，收到: {v!r}")
    y, mo, d, hh, mi, ss = m.groups()
    try:
        return (datetime(int(y), int(mo), int(d), int(hh or 0), int(mi or 0),
                         int(ss or 0)), hh is not None)
    except ValueError as e:
        raise FormulaError(f"{ctx} 不是真实日期: {v!r}（{e}）")

def _dateadd(v, n, unit):
    dt, has_time = _fdate(v, "dateadd 第一个参数")
    n = int(_fnum(n, "dateadd 数量"))
    unit = _ftext(unit).strip().lower()
    if unit in ("day", "days"):
        dt = dt + timedelta(days=n)
    elif unit in ("month", "months", "year", "years"):
        months = n if unit.startswith("month") else n * 12
        total = dt.year * 12 + (dt.month - 1) + months
        year, month = divmod(total, 12); month += 1
        if not 1 <= year <= 9999:
            raise FormulaError(f"dateadd 结果年份越界: {year}")
        day = min(dt.day, calendar.monthrange(year, month)[1])  # 月末钳制
        dt = dt.replace(year=year, month=month, day=day)
    else:
        raise FormulaError(f"dateadd 单位只能是 'days'/'months'/'years'，收到: {unit!r}")
    return dt.strftime("%Y-%m-%d %H:%M:%S") if has_time else dt.strftime("%Y-%m-%d")

_MONTHS_SHORT = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
                 "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_MONTHS_FULL = ("January", "February", "March", "April", "May", "June",
                "July", "August", "September", "October", "November", "December")
_WEEKDAYS_SHORT = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")  # weekday(): Mon=0
_WEEKDAYS_FULL = ("Monday", "Tuesday", "Wednesday", "Thursday",
                  "Friday", "Saturday", "Sunday")

def _datetime_format(v, fmt):
    """学 Airtable DATETIME_FORMAT(date, '格式串')：Moment token、大小写敏感。
    支持 YYYY/YY/MM/M/DD/D/HH/H/hh/h/mm/m/ss/s/A/a、MMM/MMMM 英文月名、
    ddd/dddd 英文星期、[字面量] 转义；其余字符原样输出。
    长 token 优先匹配（MMMM 先于 MMM/MM/M，MM 先于 M 等），非法日期与
    非字符串格式串明示报错，不猜。"""
    if not isinstance(fmt, str):
        raise FormulaError(f"datetime_format 格式串必须是字符串，收到: {fmt!r}")
    dt, _ = _fdate(v, "datetime_format 第一个参数")
    hour12 = dt.hour % 12 or 12
    # 长 token 在前，dict 保持插入顺序，逐位置按序试匹配防短 token 先吃
    tokens = {
        "MMMM": _MONTHS_FULL[dt.month - 1],
        "dddd": _WEEKDAYS_FULL[dt.weekday()],
        "YYYY": f"{dt.year:04d}",
        "MMM": _MONTHS_SHORT[dt.month - 1],
        "ddd": _WEEKDAYS_SHORT[dt.weekday()],
        "YY": f"{dt.year % 100:02d}",
        "MM": f"{dt.month:02d}", "DD": f"{dt.day:02d}",
        "HH": f"{dt.hour:02d}", "hh": f"{hour12:02d}",
        "mm": f"{dt.minute:02d}", "ss": f"{dt.second:02d}",
        "M": str(dt.month), "D": str(dt.day),
        "H": str(dt.hour), "h": str(hour12),
        "m": str(dt.minute), "s": str(dt.second),
        "A": "AM" if dt.hour < 12 else "PM",
        "a": "am" if dt.hour < 12 else "pm",
    }
    out, i = [], 0
    while i < len(fmt):
        if fmt[i] == "[":  # [字面量]：括号内原样输出，不展开 token
            end = fmt.find("]", i + 1)
            if end < 0:
                raise FormulaError(f"datetime_format 格式串字面量缺少结束 ]: {fmt!r}")
            out.append(fmt[i + 1:end]); i = end + 1; continue
        for token, value in tokens.items():
            if fmt.startswith(token, i):
                out.append(value); i += len(token); break
        else:
            out.append(fmt[i]); i += 1
    return "".join(out)

class _Parser:
    """or > and > 比较 > &拼接 > 加减 > 乘除 > 一元 > 原子。
    比较/逻辑返回 1.0/0.0；文本/日期函数返回 str/int。validate 模式只查
    语法、函数名、参数个数与引用字段，函数不真算（占位值 1.0）。"""
    def __init__(self, toks, row, known=None, validate=False):
        self.toks, self.i, self.row, self.known = toks, 0, row, known
        self.validate = validate
    def peek(self): return self.toks[self.i]
    def next(self):
        t = self.toks[self.i]; self.i += 1; return t
    def expect(self, op):
        if self.next() != ("op", op):
            raise FormulaError(f"公式缺少 {op}")
    def parse(self):
        v = self.expr()
        if self.peek()[0] != "end":
            raise FormulaError("公式有多余内容")
        return v
    def expr(self):  # or
        v = self._and()
        while self.peek()[0] == "name" and self.peek()[1].lower() == "or":
            self.next(); r = self._and()
            v = 1.0 if (_ftruthy(v) or _ftruthy(r)) else 0.0
        return v
    def _and(self):
        v = self._cmp()
        while self.peek()[0] == "name" and self.peek()[1].lower() == "and":
            self.next(); r = self._cmp()
            v = 1.0 if (_ftruthy(v) and _ftruthy(r)) else 0.0
        return v
    def _cmp(self):
        v = self._concat()
        while self.peek()[0] == "op" and self.peek()[1] in (">", "<", ">=", "<=", "=", "==", "!="):
            op = self.next()[1]; r = self._concat(); v = self._compare(op, v, r)
        return v
    @staticmethod
    def _compare(op, v, r):
        def as_num(x):
            try: return _fnum(x)
            except FormulaError: return None
        nv, nr = as_num(v), as_num(r)
        if nv is not None and nr is not None:
            a, b = nv, nr
        elif isinstance(v, str) and isinstance(r, str):
            a, b = v, r  # 文本/ISO 日期按字典序比较
        elif op in ("=", "=="):
            return 0.0
        elif op == "!=":
            return 1.0
        else:
            raise FormulaError(f"不能用 {op} 比较文本与数字: {v!r} {op} {r!r}")
        return 1.0 if {">": a > b, "<": a < b, ">=": a >= b, "<=": a <= b,
                       "=": a == b, "==": a == b, "!=": a != b}[op] else 0.0
    def _concat(self):  # & 文本拼接（学 Airtable）
        v = self._add()
        while self.peek() == ("op", "&"):
            self.next(); v = _ftext(v) + _ftext(self._add())
        return v
    def _add(self):
        v = self._term()
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.next()[1]; r = self._term()
            v = _fnum(v, f"运算符 {op}") + _fnum(r, f"运算符 {op}") if op == "+" \
                else _fnum(v, f"运算符 {op}") - _fnum(r, f"运算符 {op}")
        return v
    def _term(self):
        v = self._factor()
        while self.peek() in (("op", "*"), ("op", "/"), ("op", "%")):
            op = self.next()[1]; r = _fnum(self._factor(), f"运算符 {op}")
            v = _fnum(v, f"运算符 {op}")
            if op == "*":
                v *= r
            elif r == 0:
                raise FormulaError("除以零")
            elif op == "/":
                v /= r
            else:
                v %= r
        return v
    def _factor(self):
        t = self.next()
        if t == ("op", "-"): return -_fnum(self._factor(), "一元负号")
        if t == ("op", "+"): return _fnum(self._factor(), "一元正号")
        if t == ("op", "("):
            v = self.expr(); self.expect(")"); return v
        if t[0] in ("num", "str"): return t[1]
        if t[0] == "field": return self._field(t[1])
        if t[0] == "name":
            low = t[1].lower()
            if low == "not":
                return 0.0 if _ftruthy(self._factor()) else 1.0
            if self.peek() == ("op", "("):
                if low not in _FUNCS:
                    raise FormulaError(f"不支持的函数: {t[1]}（支持 {sorted(_FUNCS)}）")
                self.next()
                args = []
                if self.peek() != ("op", ")"):
                    args.append(self.expr())
                    while self.peek() == ("op", ","):
                        self.next(); args.append(self.expr())
                self.expect(")")
                return self._call(low, args)
            return self._field(t[1])
        raise FormulaError(f"公式语法错误: {t}")
    def _call(self, fn, args):
        lo, hi = _FUNCS[fn]
        if not lo <= len(args) <= hi:
            raise FormulaError(f"{fn} 需要 {lo}" + (f"-{hi}" if hi != lo else "") +
                               f" 个参数，收到 {len(args)}")
        if self.validate:
            return 1.0  # 只校验语法/引用/参数个数，不真算（占位）
        if fn == "if":
            return args[1] if _ftruthy(args[0]) else args[2]
        if fn in ("concat", "concatenate"):
            return "".join(_ftext(a) for a in args)
        if fn == "upper": return _ftext(args[0]).upper()
        if fn == "lower": return _ftext(args[0]).lower()
        if fn == "trim": return _ftext(args[0]).strip()
        if fn == "len": return len(_ftext(args[0]))
        if fn in ("left", "right"):
            text, n = _ftext(args[0]), int(_fnum(args[1], f"{fn} 长度"))
            if n < 0:
                raise FormulaError(f"{fn} 长度不能为负: {n}")
            return text[:n] if fn == "left" else (text[-n:] if n else "")
        if fn == "substitute":
            text, old, new = (_ftext(a) for a in args[:3])
            if old == "":
                raise FormulaError("substitute 要替换的旧文本不能为空")
            return text.replace(old, new, int(_fnum(args[3], "substitute 次数"))
                                if len(args) > 3 else -1)
        if fn == "today": return date.today().isoformat()
        if fn == "now": return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if fn == "dateadd": return _dateadd(args[0], args[1], args[2])
        if fn in ("datediff", "datetime_diff"):
            unit = _ftext(args[2]).strip().lower() if len(args) > 2 else "days"
            if unit not in ("day", "days"):
                raise FormulaError(f"{fn} 目前只支持 'days' 单位，收到: {unit!r}")
            a, _ = _fdate(args[0], f"{fn} 第一个参数")
            b, _ = _fdate(args[1], f"{fn} 第二个参数")
            # 学 Airtable DATETIME_DIFF：第一个减第二个，整数天（向零截断）
            return int((a - b).total_seconds() / 86400)
        if fn in ("is_before", "is_after"):
            a, _ = _fdate(args[0], f"{fn} 第一个参数")
            b, _ = _fdate(args[1], f"{fn} 第二个参数")
            return 1.0 if (a < b if fn == "is_before" else a > b) else 0.0
        if fn == "datestr":
            return _fdate(args[0], "datestr 参数")[0].strftime("%Y-%m-%d")
        if fn == "datetime_format":
            return _datetime_format(args[0], args[1])
        nums = [_fnum(a, f"函数 {fn}") for a in args]
        if fn in ("min", "max", "sum", "avg", "count"):
            return float({"min": min, "max": max, "sum": sum,
                          "avg": lambda a: sum(a) / len(a),
                          "count": len}[fn](nums))
        if fn == "abs": return abs(nums[0])
        if fn == "round":
            return float(round(nums[0], int(nums[1]) if len(nums) > 1 else 0))
        if fn == "pow":
            try: return float(math.pow(nums[0], nums[1]))
            except (ValueError, OverflowError) as e: raise FormulaError(f"pow 计算失败: {e}")
        if fn == "sqrt":
            if nums[0] < 0: raise FormulaError("sqrt 不能对负数开方")
            return math.sqrt(nums[0])
        if fn == "floor": return float(math.floor(nums[0]))
        if fn == "ceil": return float(math.ceil(nums[0]))
        raise FormulaError(f"不支持的函数: {fn}")
    def _field(self, name):
        if self.validate:
            if self.known is not None and name not in self.known:
                raise FormulaError(f"字段不存在: {name}")
            return 1.0
        if name not in self.row:
            raise FormulaError(f"字段不存在: {name}")
        v = self.row[name]
        if v is None or v == "":
            return None  # 数值语境按 0、文本语境按空串（见 _fnum/_ftext）
        if isinstance(v, bool):
            return 1.0 if v else 0.0
        if isinstance(v, (int, float)):
            if not math.isfinite(float(v)):
                raise FormulaError(f"字段 {name} 不是有限数字: {v!r}")
            return float(v)
        if isinstance(v, list):
            return _ftext(v)
        try:  # 数字型文本字段保持旧行为：按数值参与运算
            f = float(v)
            if math.isfinite(f):
                return f
        except (TypeError, ValueError):
            pass
        return str(v)  # 文本/日期字段原样返回，供文本/日期函数使用

def eval_formula(expr, row):
    """安全求值（不用 eval）：四则/取模/括号/比较/and/or/not/if/{字段}引用、
    数值函数 min/max/abs/round/sum/avg/count/pow/sqrt/floor/ceil、
    文本函数 concat/concatenate/upper/lower/trim/len/left/right/substitute
    与 & 拼接、字符串字面量（单/双引号）、
    日期函数 today/now/dateadd/datediff/datetime_diff/is_before/is_after/datestr/
    datetime_format（Moment 格式 token，见 _datetime_format）。
    结果可为数值、文本或整数（len/datediff）。"""
    if not expr or not str(expr).strip():
        raise FormulaError("公式为空")
    return _Parser(_tokenize(str(expr)), row or {}).parse()

def validate_formula(expr, field_names=None):
    """只校验语法、函数名、参数个数与引用字段，不真算。返回 True 或抛 FormulaError。"""
    if not expr or not str(expr).strip():
        raise FormulaError("公式为空")
    _Parser(_tokenize(str(expr)), {},
            known=set(field_names) if field_names is not None else None,
            validate=True).parse()
    return True

def formula_refs(expr):
    # 先去掉字符串字面量，避免把 '...' 里的 {x} 当字段引用
    bare = re.sub(r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"", "''", str(expr or ""))
    return [m.strip() for m in re.findall(r"\{([^}]+)\}", bare)]

# ---------------- 重复侦测（学 Airtable Dedupe 扩展思路，自己实现） ----------------
# exact=原值全等；similar=归一化后全等（NFKC 全半角统一、casefold 大小写、
# 首尾 trim、内部连续空白折叠为单个空格）；fuzzy=归一化后逐字段相似度
# （difflib SequenceMatcher ratio）全部 >= threshold 才算同组，易误报只报告。
_DEDUPE_MODES = ("exact", "similar", "fuzzy")
_DEDUPE_KEEPS = ("first", "newest", "most-complete")

def _is_empty_value(v):
    """空值口径：None / 空串 / 纯空白串 / 空列表。0 与 False 是有值，不算空。"""
    return v is None or v == [] or (isinstance(v, str) and not v.strip())

def _parse_calendar_value(v):
    """日历日期值解析：空值返回 None；接受 YYYY-MM-DD 与
    YYYY-MM-DD HH:MM[:SS]（公式 now() 结果，取日期部分）；坏值抛 ValueError
    不猜不修正。date 字段存的恒为 YYYY-MM-DD，公式字段结果为日期字符串。"""
    if _is_empty_value(v):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if not isinstance(v, str):
        raise ValueError(f"不是日期值: {v!r}")
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})"
                     r"(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?", v.strip())
    if not m:
        raise ValueError(f"不是日期值 YYYY-MM-DD: {v!r}")
    y, mo, dd, hh, mi, ss = m.groups()
    if hh is not None and not (int(hh) < 24 and int(mi) < 60
                               and int(ss or 0) < 60):
        raise ValueError(f"不是合法时间: {v!r}")
    try:
        return date(int(y), int(mo), int(dd))
    except ValueError:
        raise ValueError(f"不是合法日期: {v!r}")

def _normalize_similar(v):
    if _is_empty_value(v):
        return None
    if isinstance(v, bool):
        return ("bool", v)
    if isinstance(v, (int, float)):
        return ("num", float(v))
    if isinstance(v, list):  # 多选：逐项归一化、顺序无关
        return ("list", tuple(sorted(str(_normalize_similar(x)) for x in v)))
    s = unicodedata.normalize("NFKC", str(v)).casefold()
    return ("str", " ".join(s.split()))

def _canonical_exact(v):
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return ("bool", v)
    if isinstance(v, (int, float)):
        return ("num", float(v))
    if isinstance(v, list):
        return ("list", tuple(_canonical_exact(x) for x in v))
    return ("str", str(v))

def _fuzzy_field_ratio(a, b):
    """单字段相似度：都空=1，一空一有=0，非文本须全等才=1。"""
    if _is_empty_value(a) and _is_empty_value(b):
        return 1.0
    if _is_empty_value(a) or _is_empty_value(b):
        return 0.0
    if isinstance(a, str) and isinstance(b, str):
        na, nb = _normalize_similar(a)[1], _normalize_similar(b)[1]
        return difflib.SequenceMatcher(None, na, nb).ratio()
    return 1.0 if _canonical_exact(a) == _canonical_exact(b) else 0.0

# ---------------- 数据库 ----------------
class Database:
    def __init__(self, path=":memory:"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self):
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS _puppy_tables(name TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS _puppy_fields(tbl TEXT, name TEXT, ftype TEXT,
            options TEXT DEFAULT '[]', formula TEXT DEFAULT '', PRIMARY KEY(tbl,name));
        CREATE TABLE IF NOT EXISTS _puppy_views(name TEXT PRIMARY KEY, tbl TEXT,
            filters TEXT DEFAULT '[]', sort TEXT DEFAULT 'null');
        CREATE TABLE IF NOT EXISTS _puppy_history(id INTEGER PRIMARY KEY AUTOINCREMENT,
            tbl TEXT, row_id INTEGER, action TEXT, before_json TEXT, after_json TEXT,
            created_at TEXT, undone INTEGER DEFAULT 0);
        """)
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(_puppy_fields)")]
        for col, ddl in (("required", "INTEGER DEFAULT 0"), ("is_unique", "INTEGER DEFAULT 0"),
                         ("default_value", "TEXT")):
            if col not in cols:
                self.conn.execute(f"ALTER TABLE _puppy_fields ADD COLUMN {col} {ddl}")
        for t in self.list_tables():  # 老库迁移：补创建时间/更新时间列
            tcols = [r[1] for r in self.conn.execute(f"PRAGMA table_info({_q(t)})")]
            for c in ("_created_at", "_updated_at"):
                if c not in tcols:
                    self.conn.execute(f"ALTER TABLE {_q(t)} ADD COLUMN {_q(c)} TEXT")
        self.conn.commit()

    def close(self):
        self.conn.close()

    def __enter__(self): return self
    def __exit__(self, *a): self.close()

    # ---------- 表格 ----------
    def list_tables(self):
        return [r[0] for r in self.conn.execute(
            "SELECT name FROM _puppy_tables ORDER BY name")]

    def _require_table(self, name):
        if name not in self.list_tables():
            raise KeyError(f"表格不存在: {name}")

    def _validate_field_spec(self, fname, ftype, extra, all_names):
        _q(fname)
        if fname in _RESERVED:
            raise ValueError(f"字段名保留: {fname}")
        if ftype not in FIELD_TYPES:
            raise ValueError(f"未知字段类型: {ftype}（支持 {sorted(FIELD_TYPES)}）")
        if ftype == "formula":
            validate_formula(extra.get("formula", ""), all_names - {fname})
        if ftype in ("select", "multi") and extra.get("options") is not None \
                and not isinstance(extra["options"], (list, tuple)):
            raise ValueError("options 必须是列表")

    def create_table(self, name, fields):
        """fields: [(字段名, 类型)] 或 [(字段名, 类型, {options/formula/required/unique/default})]"""
        _q(name)
        if name in self.list_tables():
            raise ValueError(f"表格已存在: {name}")
        if not fields:
            raise ValueError("至少需要一个字段")
        names = [f[0] for f in fields]
        if len(names) != len(set(names)):
            raise ValueError("字段名重复")
        specs = []
        for f in fields:
            extra = dict(f[2]) if len(f) > 2 and f[2] else {}
            self._validate_field_spec(f[0], f[1], extra, set(names))
            specs.append((f[0], f[1], extra))
        try:
            cols = ", ".join(f"{_q(n)} {_sqltype(t)}" for n, t, _ in specs)
            self.conn.execute(f"CREATE TABLE {_q(name)}(_id INTEGER PRIMARY KEY AUTOINCREMENT, "
                              f"{cols}, _created_at TEXT, _updated_at TEXT)")
            for n, t, e in specs:
                self.conn.execute(
                    "INSERT INTO _puppy_fields(tbl,name,ftype,options,formula,required,"
                    "is_unique,default_value) VALUES(?,?,?,?,?,?,?,?)",
                    (name, n, t, json.dumps(list(e.get("options", [])), ensure_ascii=False),
                     e.get("formula", ""), 1 if e.get("required") else 0,
                     1 if e.get("unique") else 0,
                     json.dumps(e["default"], ensure_ascii=False) if "default" in e else None))
            self.conn.execute("INSERT INTO _puppy_tables VALUES(?)", (name,))
            self.conn.commit()
        except Exception:
            self.conn.rollback(); raise
        return name

    def preview_drop_table(self, name):
        self._require_table(name)
        n = self.conn.execute(f"SELECT COUNT(*) FROM {_q(name)}").fetchone()[0]
        return {"table": name, "rows": n, "fields": [f["name"] for f in self.list_fields(name)],
                "views": [v["name"] for v in self.list_views(name)]}

    def drop_table(self, name, confirmed=False):
        if not confirmed:
            raise PermissionError("删除表格需要确认（confirmed=True），可先 preview_drop_table 预览")
        self._require_table(name)
        try:
            self.conn.execute(f"DROP TABLE {_q(name)}")
            for sql in ("DELETE FROM _puppy_tables WHERE name=?",
                        "DELETE FROM _puppy_fields WHERE tbl=?",
                        "DELETE FROM _puppy_views WHERE tbl=?",
                        "DELETE FROM _puppy_history WHERE tbl=?"):
                self.conn.execute(sql, (name,))
            self.conn.commit()
        except Exception:
            self.conn.rollback(); raise

    def list_fields(self, table):
        self._require_table(table)
        out = []
        for r in self.conn.execute(
                "SELECT * FROM _puppy_fields WHERE tbl=? ORDER BY rowid", (table,)):
            d = {"name": r["name"], "type": r["ftype"],
                 "options": json.loads(r["options"] or "[]"), "formula": r["formula"] or "",
                 "required": bool(r["required"]), "unique": bool(r["is_unique"])}
            if r["default_value"] is not None:
                d["default"] = json.loads(r["default_value"])
            out.append(d)
        return out

    def add_field(self, table, name, ftype, options=None, formula="",
                  required=False, unique=False, default=None):
        self._require_table(table)
        existing = [f["name"] for f in self.list_fields(table)]
        if name in existing:
            raise ValueError("字段已存在")
        extra = {"options": options or [], "formula": formula}
        self._validate_field_spec(name, ftype, extra, set(existing) | {name})
        try:
            self.conn.execute(f"ALTER TABLE {_q(table)} ADD COLUMN {_q(name)} {_sqltype(ftype)}")
            self.conn.execute(
                "INSERT INTO _puppy_fields(tbl,name,ftype,options,formula,required,"
                "is_unique,default_value) VALUES(?,?,?,?,?,?,?,?)",
                (table, name, ftype, json.dumps(list(options or []), ensure_ascii=False),
                 formula, 1 if required else 0, 1 if unique else 0,
                 json.dumps(default, ensure_ascii=False) if default is not None else None))
            self.conn.commit()
        except Exception:
            self.conn.rollback(); raise

    def preview_delete_field(self, table, name):
        fields = {f["name"]: f for f in self.list_fields(table)}
        if name not in fields:
            raise KeyError(f"字段不存在: {name}")
        non_empty = self.conn.execute(
            f"SELECT COUNT(*) FROM {_q(table)} WHERE {_q(name)} IS NOT NULL AND {_q(name)}!=''"
        ).fetchone()[0] if fields[name]["type"] != "formula" else 0
        referenced = [f["name"] for f in fields.values()
                      if f["type"] == "formula" and name in formula_refs(f["formula"])]
        return {"table": table, "field": name, "non_empty_rows": non_empty,
                "referenced_by_formulas": referenced}

    def delete_field(self, table, name, confirmed=False):
        if not confirmed:
            raise PermissionError("删除字段需要确认（confirmed=True），可先 preview_delete_field 预览")
        info = self.preview_delete_field(table, name)
        if info["referenced_by_formulas"]:
            raise ValueError(f"字段被公式引用 {info['referenced_by_formulas']}，先改公式再删")
        if len(self.list_fields(table)) <= 1:
            raise ValueError("表格至少保留一个字段")
        try:
            self.conn.execute(f"ALTER TABLE {_q(table)} DROP COLUMN {_q(name)}")
            self.conn.execute("DELETE FROM _puppy_fields WHERE tbl=? AND name=?", (table, name))
            self.conn.commit()
        except Exception:
            self.conn.rollback(); raise

    def rename_table(self, old, new, confirmed=False):
        if not confirmed:
            raise PermissionError("重命名表格需要确认（confirmed=True）")
        self._require_table(old); _q(new)
        if new in self.list_tables():
            raise ValueError(f"表格已存在: {new}")
        try:
            self.conn.execute(f"ALTER TABLE {_q(old)} RENAME TO {_q(new)}")
            for sql in ("UPDATE _puppy_tables SET name=? WHERE name=?",
                        "UPDATE _puppy_fields SET tbl=? WHERE tbl=?",
                        "UPDATE _puppy_views SET tbl=? WHERE tbl=?",
                        "UPDATE _puppy_history SET tbl=? WHERE tbl=?"):
                self.conn.execute(sql, (new, old))
            self.conn.commit()
        except Exception:
            self.conn.rollback(); raise
        return new

    def rename_field(self, table, old, new, confirmed=False):
        if not confirmed:
            raise PermissionError("重命名字段需要确认（confirmed=True）")
        names = [f["name"] for f in self.list_fields(table)]
        if old not in names:
            raise KeyError(f"字段不存在: {old}")
        _q(new)
        if new in names or new in _RESERVED:
            raise ValueError(f"字段名重复/保留: {new}")
        try:
            self.conn.execute(f"ALTER TABLE {_q(table)} RENAME COLUMN {_q(old)} TO {_q(new)}")
            self.conn.execute("UPDATE _puppy_fields SET name=? WHERE tbl=? AND name=?",
                              (new, table, old))
            for f in self.list_fields(table):  # 同步公式里的 {旧名} 引用
                if f["type"] == "formula" and old in formula_refs(f["formula"]):
                    self.conn.execute(
                        "UPDATE _puppy_fields SET formula=? WHERE tbl=? AND name=?",
                        (f["formula"].replace("{" + old + "}", "{" + new + "}"), table, f["name"]))
            for v in self.list_views(table):  # 同步视图筛选/排序引用
                filters = [dict(x, field=new) if x.get("field") == old else x
                           for x in v["filters"]]
                sort = v["sort"]
                if sort and sort[0] == old:
                    sort = [new] + list(sort[1:])
                self.conn.execute("UPDATE _puppy_views SET filters=?, sort=? WHERE name=?",
                                  (json.dumps(filters, ensure_ascii=False),
                                   json.dumps(sort, ensure_ascii=False), v["name"]))
            self.conn.commit()
        except Exception:
            self.conn.rollback(); raise
        return new

    def duplicate_table(self, table, new_name, include_data=True):
        fields = self.list_fields(table)
        specs = []
        for f in fields:
            e = {"options": f["options"], "formula": f["formula"],
                 "required": f["required"], "unique": f["unique"]}
            if "default" in f:
                e["default"] = f["default"]
            specs.append((f["name"], f["type"], e))
        self.create_table(new_name, specs)
        n = 0
        if include_data:
            for r in self.list_rows(table):
                self.add_row(new_name, {f["name"]: r.get(f["name"]) for f in fields
                                        if f["type"] != "formula"})
                n += 1
        return {"table": new_name, "rows_copied": n}

    # ---------- 值校验/转换 ----------
    def _coerce(self, field, value):
        if value is None or value == "":
            return None
        t, name = field["type"], field["name"]
        if t == "number":
            if isinstance(value, bool):
                raise ValueError(f"字段 {name} 需要数字: {value!r}")
            try: f = float(value)
            except (TypeError, ValueError):
                raise ValueError(f"字段 {name} 需要数字: {value!r}")
            if not math.isfinite(f):
                raise ValueError(f"字段 {name} 需要有限数字: {value!r}")
            return f
        if t == "rating":
            try: f = float(value)
            except (TypeError, ValueError):
                raise ValueError(f"字段 {name} 需要 0-5 评分: {value!r}")
            if f != int(f) or not 0 <= f <= 5:
                raise ValueError(f"字段 {name} 需要 0-5 整数评分: {value!r}")
            return int(f)
        if t == "date":
            s = str(value).strip()
            try: date.fromisoformat(s)
            except ValueError:
                raise ValueError(f"字段 {name} 需要日期 YYYY-MM-DD: {value!r}")
            if len(s) != 10:
                raise ValueError(f"字段 {name} 需要日期 YYYY-MM-DD: {value!r}")
            return s
        if t == "select":
            if field["options"] and str(value) not in field["options"]:
                raise ValueError(f"字段 {name} 只能选 {field['options']}，收到 {value!r}")
            return str(value)
        if t == "multi":
            if isinstance(value, (list, tuple)):
                items = [str(x).strip() for x in value if str(x).strip()]
            else:
                items = [x.strip() for x in re.split(r"[;；|]", str(value)) if x.strip()]
            items = list(dict.fromkeys(items))
            if field["options"]:
                bad = [x for x in items if x not in field["options"]]
                if bad:
                    raise ValueError(f"字段 {name} 只能选 {field['options']}，收到 {bad}")
            return json.dumps(items, ensure_ascii=False) if items else None
        if t == "checkbox":
            if value in (True, 1, "1", "true", "True", "TRUE", "是", "✓", "yes", "Y"):
                return 1
            if value in (False, 0, "0", "false", "False", "FALSE", "否", "✗", "no", "N"):
                return 0
            raise ValueError(f"字段 {name} 需要勾选值（是/否/true/false）: {value!r}")
        if t == "url":
            s = str(value).strip(); p = urlparse(s)
            if p.scheme not in ("http", "https") or not p.netloc:
                raise ValueError(f"字段 {name} 需要 http/https 网址: {value!r}")
            return s
        if t == "email":
            s = str(value).strip()
            if not _EMAIL_RE.match(s):
                raise ValueError(f"字段 {name} 需要邮箱格式: {value!r}")
            return s
        if t == "formula":
            return None
        return str(value)

    def _check_constraints(self, table, fields, coerced, exclude_id=None):
        for name, f in fields.items():
            v = coerced.get(name)
            if f.get("required") and f["type"] != "formula" and (v is None or v == ""):
                # 更新时未传该字段不算清空
                if exclude_id is None or name in coerced:
                    raise ValueError(f"字段 {name} 必填")
            if f.get("unique") and v is not None:
                sql = f"SELECT _id FROM {_q(table)} WHERE {_q(name)}=?"
                args = [v]
                if exclude_id is not None:
                    sql += " AND _id!=?"; args.append(exclude_id)
                if self.conn.execute(sql, args).fetchone():
                    raise ValueError(f"字段 {name} 要求唯一，已有相同值: {v!r}")

    def _prepare(self, table, values, for_update=False):
        fields = {f["name"]: f for f in self.list_fields(table)}
        unknown = set(values) - set(fields)
        if unknown:
            raise ValueError(f"未知字段: {sorted(unknown)}")
        vals = dict(values)
        if not for_update:
            for name, f in fields.items():
                if name not in vals and "default" in f and f["type"] != "formula":
                    vals[name] = f["default"]
        coerced = {c: self._coerce(fields[c], v) for c, v in vals.items()
                   if fields[c]["type"] != "formula"}
        if not for_update:  # 必填检查覆盖未传字段
            for name, f in fields.items():
                if name not in coerced and f["type"] != "formula":
                    coerced.setdefault(name, None)
            self._check_constraints(table, fields,
                                    {k: v for k, v in coerced.items() if k in vals} |
                                    {k: None for k in coerced if k not in vals})
            coerced = {k: v for k, v in coerced.items() if k in vals}
        return fields, coerced

    # ---------- 历史/撤销 ----------
    def _raw_row(self, table, row_id):
        r = self.conn.execute(f"SELECT * FROM {_q(table)} WHERE _id=?", (row_id,)).fetchone()
        return dict(r) if r else None

    def _record(self, table, row_id, action, before, after):
        self.conn.execute(
            "INSERT INTO _puppy_history(tbl,row_id,action,before_json,after_json,created_at) "
            "VALUES(?,?,?,?,?,?)",
            (table, row_id, action,
             json.dumps(before, ensure_ascii=False) if before is not None else None,
             json.dumps(after, ensure_ascii=False) if after is not None else None, _now()))

    def history(self, table=None, limit=50):
        q = "SELECT * FROM _puppy_history"
        args = []
        if table:
            q += " WHERE tbl=?"; args.append(table)
        q += " ORDER BY id DESC LIMIT ?"; args.append(int(limit))
        return [{"id": r["id"], "table": r["tbl"], "row_id": r["row_id"],
                 "action": r["action"], "created_at": r["created_at"],
                 "undone": bool(r["undone"])} for r in self.conn.execute(q, args)]

    def preview_undo(self):
        r = self.conn.execute(
            "SELECT * FROM _puppy_history WHERE undone=0 ORDER BY id DESC LIMIT 1").fetchone()
        if not r:
            return None
        return {"history_id": r["id"], "table": r["tbl"], "row_id": r["row_id"],
                "action": r["action"], "created_at": r["created_at"]}

    def undo_last(self, confirmed=False):
        """撤销最近一次行增/改/删。需确认。"""
        if not confirmed:
            raise PermissionError("撤销需要确认（confirmed=True），可先 preview_undo 预览")
        r = self.conn.execute(
            "SELECT * FROM _puppy_history WHERE undone=0 ORDER BY id DESC LIMIT 1").fetchone()
        if not r:
            raise ValueError("没有可撤销的操作")
        table, row_id, action = r["tbl"], r["row_id"], r["action"]
        if table not in self.list_tables():
            raise KeyError(f"表格已不存在，无法撤销: {table}")
        before = json.loads(r["before_json"]) if r["before_json"] else None
        field_names = [f["name"] for f in self.list_fields(table)
                       if f["type"] != "formula"]
        try:
            if action == "add":
                self.conn.execute(f"DELETE FROM {_q(table)} WHERE _id=?", (row_id,))
            elif action == "delete":
                if self._raw_row(table, row_id):
                    raise ValueError(f"行 id={row_id} 已被占用，无法恢复")
                cols = ["_id"] + [c for c in field_names if c in before] + \
                       [c for c in ("_created_at", "_updated_at") if c in before]
                self.conn.execute(
                    f"INSERT INTO {_q(table)}({','.join(_q(c) for c in cols)}) "
                    f"VALUES({','.join('?' * len(cols))})",
                    [before.get(c) for c in cols])
            elif action == "update":
                cols = [c for c in field_names if c in before]
                self.conn.execute(
                    f"UPDATE {_q(table)} SET {','.join(_q(c) + '=?' for c in cols)},"
                    f"_updated_at=? WHERE _id=?",
                    [before.get(c) for c in cols] + [_now(), row_id])
            self.conn.execute("UPDATE _puppy_history SET undone=1 WHERE id=?", (r["id"],))
            self.conn.commit()
        except Exception:
            self.conn.rollback(); raise
        return {"undone_action": action, "table": table, "row_id": row_id}

    # ---------- 行 ----------
    def add_row(self, table, values):
        fields, coerced = self._prepare(table, values)
        self._check_constraints(table, fields, coerced)
        cols = list(coerced)
        now = _now()
        try:
            cur = self.conn.execute(
                f"INSERT INTO {_q(table)}({','.join(_q(c) for c in cols + ['_created_at', '_updated_at'])}) "
                f"VALUES({','.join('?' * (len(cols) + 2))})",
                [coerced[c] for c in cols] + [now, now])
            rid = cur.lastrowid
            self._record(table, rid, "add", None, self._raw_row(table, rid))
            self.conn.commit()
        except Exception:
            self.conn.rollback(); raise
        return rid

    def update_row(self, table, row_id, values):
        fields, coerced = self._prepare(table, values, for_update=True)
        before = self._raw_row(table, row_id) if table in self.list_tables() else None
        if before is None:
            raise KeyError(f"行不存在: {row_id}")
        if not coerced:
            raise ValueError("没有可更新的字段（公式字段不可直接改）")
        self._check_constraints(table, fields, coerced, exclude_id=row_id)
        try:
            self.conn.execute(
                f"UPDATE {_q(table)} SET {','.join(_q(c) + '=?' for c in coerced)},"
                f"_updated_at=? WHERE _id=?",
                list(coerced.values()) + [_now(), row_id])
            self._record(table, row_id, "update", before, self._raw_row(table, row_id))
            self.conn.commit()
        except Exception:
            self.conn.rollback(); raise

    def delete_row(self, table, row_id, confirmed=False):
        if not confirmed:
            raise PermissionError("删除行需要确认（confirmed=True）")
        self._require_table(table)
        before = self._raw_row(table, row_id)
        if before is None:
            raise KeyError(f"行不存在: {row_id}")
        try:
            self.conn.execute(f"DELETE FROM {_q(table)} WHERE _id=?", (row_id,))
            self._record(table, row_id, "delete", before, None)
            self.conn.commit()
        except Exception:
            self.conn.rollback(); raise

    def duplicate_row(self, table, row_id):
        rows = [r for r in self.list_rows(table) if r["_id"] == row_id]
        if not rows:
            raise KeyError(f"行不存在: {row_id}")
        r = rows[0]
        return self.add_row(table, {f["name"]: r.get(f["name"])
                                    for f in self.list_fields(table)
                                    if f["type"] != "formula"})

    def _present(self, table, row, fields=None):
        d = dict(row)
        fields = fields if fields is not None else self.list_fields(table)
        for f in fields:
            v = d.get(f["name"])
            if f["type"] == "checkbox" and v is not None:
                d[f["name"]] = bool(v)
            elif f["type"] == "multi":
                try: d[f["name"]] = json.loads(v) if v else []
                except (TypeError, ValueError): d[f["name"]] = [v]
            elif f["type"] == "rating" and v is not None:
                d[f["name"]] = int(v)
        formulas = [f for f in fields if f["type"] == "formula"]
        pending = list(formulas)
        for _ in range(len(formulas) + 1):  # 公式可引用排在后面的公式字段
            if not pending:
                break
            still = []
            for f in pending:
                try:
                    d[f["name"]] = eval_formula(f["formula"], d)
                except FormulaError as e:
                    d[f["name"]] = f"#公式错误:{e}"; still.append(f)
            if len(still) == len(pending):
                break
            pending = still
        return d

    def get_row(self, table, row_id):
        self._require_table(table)
        raw = self._raw_row(table, row_id)
        return self._present(table, raw) if raw else None

    # ---------- 查询：筛选/搜索/多重排序/分页 ----------
    def list_rows(self, table, filters=None, sort=None, search=None, limit=None, offset=0):
        """filters: [{field,op,value}]；sort: (field,dir) 或 [(field,dir),...] 多重排序；
        search: 全字段关键词；limit/offset 分页。"""
        self._require_table(table)
        fields = self.list_fields(table)
        names = {f["name"] for f in fields} | {"_id"}
        for flt in (filters or []):
            if flt.get("field") not in names:
                raise ValueError(f"筛选字段不存在: {flt.get('field')}")
            if flt.get("op", "eq") not in _OPS:
                raise ValueError(f"未知筛选操作: {flt.get('op')}")
        sorts = []
        if sort:
            sorts = [sort] if isinstance(sort, (list, tuple)) and sort and \
                isinstance(sort[0], str) else list(sort)
            for s in sorts:
                if s[0] not in names:
                    raise ValueError(f"排序字段不存在: {s[0]}")
                if len(s) > 1 and s[1] not in ("asc", "desc"):
                    raise ValueError(f"排序方向只能 asc/desc: {s[1]}")
        if limit is not None and (not isinstance(limit, int) or limit < 0):
            raise ValueError("limit 必须是非负整数")
        if not isinstance(offset, int) or offset < 0:
            raise ValueError("offset 必须是非负整数")
        rows = [self._present(table, r, fields) for r in
                self.conn.execute(f"SELECT * FROM {_q(table)} ORDER BY _id")]
        for flt in (filters or []):
            rows = [r for r in rows if _match(r.get(flt["field"]),
                                              flt.get("op", "eq"), flt.get("value"))]
        if search:
            kw = str(search).lower()
            rows = [r for r in rows if kw in " ".join(
                _display(r.get(f["name"])) for f in fields).lower()]
        if sorts:
            def cmp(a, b):
                for s in sorts:
                    va, vb = a.get(s[0]), b.get(s[0])
                    if va is None and vb is None:
                        continue
                    if va is None: return 1   # 空值永远排最后
                    if vb is None: return -1
                    ka, kb = _sort_key(va), _sort_key(vb)
                    if ka != kb:
                        r = -1 if ka < kb else 1
                        return -r if len(s) > 1 and s[1] == "desc" else r
                return 0
            rows.sort(key=cmp_to_key(cmp))
        return rows[offset:offset + limit] if limit is not None else rows[offset:]

    def count_rows(self, table, filters=None, search=None):
        return len(self.list_rows(table, filters, search=search))

    def search_all(self, keyword, limit_per_table=50):
        """跨所有表格全文搜索，返回 {表名: [行...]}（只含命中的表）。"""
        return {t: rows for t in self.list_tables()
                if (rows := self.list_rows(t, search=keyword, limit=limit_per_table))}

    # ---------- 分组汇总 / 表格统计 ----------
    def group_summary(self, table, group_field, value_field=None, filters=None, search=None):
        """按字段分组：计数 + 数值字段的合计/平均/最小/最大（学 Airtable/NocoDB 分组聚合）。"""
        names = [f["name"] for f in self.list_fields(table)]
        for fn in (group_field, value_field):
            if fn is not None and fn not in names:
                raise ValueError(f"字段不存在: {fn}")
        groups = {}
        for r in self.list_rows(table, filters, search=search):
            key = r.get(group_field)
            keys = key if isinstance(key, list) and key else [key]
            for k in keys:
                g = groups.setdefault("(空)" if k in (None, "") else k,
                                      {"group": "(空)" if k in (None, "") else k,
                                       "count": 0, "_vals": []})
                g["count"] += 1
                if value_field is not None:
                    v = r.get(value_field)
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        g["_vals"].append(float(v))
        out = []
        for g in sorted(groups.values(), key=lambda x: str(x["group"])):
            vals = g.pop("_vals")
            g.update({"sum": sum(vals) if vals else None,
                      "avg": round(sum(vals) / len(vals), 4) if vals else None,
                      "min": min(vals) if vals else None,
                      "max": max(vals) if vals else None})
            out.append(g)
        return out


    def rollup(self, table, key_field, other_table, other_key_field, value_field=None):
        """跨表汇总（学 Airtable lookup/rollup/count、Notion relation+rollup）：
        按 key_field == other_key_field 把另一张表的行挂到本表每行上，
        给出 count 与数值字段 sum/avg/min/max、去重 lookup 值（最多 20 个）。
        本表无关联字段类型，故按键值匹配（字符串化后比，1 与 "1" 视为同键）；
        空键不匹配任何行；另一表挂不上的行、重复键都如实报告不静默吞。"""
        for tbl, fields in ((table, (key_field,)),
                            (other_table, (other_key_field, value_field))):
            names = {f["name"] for f in self.list_fields(tbl)} | {"_id"}
            for fn in fields:
                if fn is not None and fn not in names:
                    raise ValueError(f"字段不存在: {tbl}.{fn}")
        def norm(v):
            return None if v in (None, "", []) else str(v).strip()
        right = {}
        empty_right = 0
        for r in self.list_rows(other_table):
            k = norm(r.get(other_key_field))
            if k is None:
                empty_right += 1
            else:
                right.setdefault(k, []).append(r)
        rows, seen_keys, matched_right = [], {}, set()
        empty_left = 0
        for r in self.list_rows(table):
            k = norm(r.get(key_field))
            if k is None:
                empty_left += 1
                hits = []
            else:
                seen_keys[k] = seen_keys.get(k, 0) + 1
                hits = right.get(k, [])
                if hits:
                    matched_right.add(k)
            vals = [float(h[value_field]) for h in hits
                    if value_field is not None
                    and isinstance(h.get(value_field), (int, float))
                    and not isinstance(h.get(value_field), bool)]
            lookup = []
            if value_field is not None:
                for h in hits:
                    v = h.get(value_field)
                    if v not in (None, "", []) and v not in lookup:
                        lookup.append(v)
            rows.append({"_id": r["_id"], "key": r.get(key_field),
                         "count": len(hits),
                         "sum": sum(vals) if vals else None,
                         "avg": round(sum(vals) / len(vals), 4) if vals else None,
                         "min": min(vals) if vals else None,
                         "max": max(vals) if vals else None,
                         "lookup_values": lookup[:20],
                         "lookup_truncated": len(lookup) > 20})
        unmatched = [r for k, rs in right.items() if k not in matched_right
                     for r in rs]
        return {"table": table, "key_field": key_field,
                "other_table": other_table, "other_key_field": other_key_field,
                "value_field": value_field, "rows": rows,
                "unmatched_other_count": len(unmatched),
                "unmatched_other_sample": [
                    {"_id": r["_id"], "key": r.get(other_key_field)}
                    for r in unmatched[:20]],
                "empty_key_rows": empty_left, "empty_other_key_rows": empty_right,
                "duplicate_keys": sorted(k for k, n in seen_keys.items() if n > 1),
                "note": "按键值字符串化匹配（非真关联字段）；空键不匹配；"
                        "count=0 表示另一表无对应行。"}

    def table_stats(self, table):
        fields = self.list_fields(table)
        rows = self.list_rows(table)
        stats = {"table": table, "rows": len(rows), "fields": len(fields), "columns": {}}
        for f in fields:
            vals = [r.get(f["name"]) for r in rows]
            present = [v for v in vals if v not in (None, "", [])]
            col = {"type": f["type"], "filled": len(present),
                   "empty": len(vals) - len(present)}
            nums = [float(v) for v in present
                    if isinstance(v, (int, float)) and not isinstance(v, bool)]
            if nums and f["type"] in ("number", "formula", "rating"):
                col.update({"sum": sum(nums), "avg": round(sum(nums) / len(nums), 4),
                            "min": min(nums), "max": max(nums)})
            if f["type"] == "checkbox":
                col["checked"] = sum(1 for v in present if v is True)
            if f["type"] in ("select", "multi"):
                dist = {}
                for v in present:
                    for k in (v if isinstance(v, list) else [v]):
                        dist[k] = dist.get(k, 0) + 1
                col["distribution"] = dist
            stats["columns"][f["name"]] = col
        return stats

    # ---------- 看板（学 NocoDB/Baserow/Airtable Kanban） ----------
    def _kanban_stack_field(self, table, stack_field):
        fields = self.list_fields(table)
        by_name = {f["name"]: f for f in fields}
        if stack_field not in by_name:
            raise ValueError(f"字段不存在: {stack_field}")
        f = by_name[stack_field]
        if f["type"] != "select":
            raise ValueError(
                f"看板分列字段必须是单选（select），{stack_field} 是 "
                f"{FIELD_TYPES.get(f['type'], f['type'])}；不支持文本/多选/公式字段分组"
                "（与 Airtable 单字段 stacking 一致）")
        if not f["options"]:
            raise ValueError(f"单选字段 {stack_field} 未定义选项，无法分列")
        return fields, f

    def kanban_board(self, table, stack_field, card_fields=None, sum_field=None):
        """看板（只读不改数据）：按单选字段分列，列顺序=选项定义顺序；
        空值进「未分类」列（始终存在，哪怕为空，方便移卡目标可见）；
        选项外的旧值各成一列（kind=unknown，排在选项列之后、未分类之前）不丢卡。
        卡面字段默认取除分列字段外前 4 个字段，空字段不显示（学 Airtable）；
        sum_field 给每列数值合计，非数值跳过并计数（sum_skipped），空值另计
        sum_empty，无数值时 sum 为 None 不编 0。"""
        fields, stack = self._kanban_stack_field(table, stack_field)
        names = [f["name"] for f in fields]
        if card_fields is None:
            card_fields = [n for n in names if n != stack_field][:4]
        else:
            if isinstance(card_fields, str):
                card_fields = [x.strip() for x in card_fields.split(",") if x.strip()]
            card_fields = list(dict.fromkeys(card_fields or []))
            bad = [c for c in card_fields if c not in names]
            if bad:
                raise ValueError(f"卡面字段不存在: {bad}")
        if sum_field is not None and sum_field not in names:
            raise ValueError(f"汇总字段不存在: {sum_field}")
        def new_col(key, title, kind):
            return {"key": key, "title": title, "kind": kind, "count": 0,
                    "sum": None, "sum_count": 0, "sum_skipped": 0, "sum_empty": 0,
                    "cards": [], "_sum": 0.0}
        cols = [new_col(o, o, "option") for o in stack["options"]]
        by_key = {c["key"]: c for c in cols}
        unknown_cols, uncat = {}, new_col(None, "未分类", "uncategorized")
        rows = self.list_rows(table)
        for r in rows:
            v = r.get(stack_field)
            if _is_empty_value(v):
                col = uncat
            elif v in by_key:
                col = by_key[v]
            else:
                col = unknown_cols.setdefault(v, new_col(v, str(v), "unknown"))
            card = {"id": r["_id"], "fields": {
                c: r.get(c) for c in card_fields if not _is_empty_value(r.get(c))}}
            col["cards"].append(card); col["count"] += 1
            if sum_field is not None:
                sv = r.get(sum_field)
                if _is_empty_value(sv):
                    col["sum_empty"] += 1
                elif isinstance(sv, (int, float)) and not isinstance(sv, bool) \
                        and math.isfinite(float(sv)):
                    col["_sum"] += float(sv); col["sum_count"] += 1
                else:
                    col["sum_skipped"] += 1
        columns = cols + list(unknown_cols.values()) + [uncat]
        for c in columns:
            total = c.pop("_sum")
            c["sum"] = round(total, 4) if sum_field is not None and c["sum_count"] else None
        return {"table": table, "stack_field": stack_field,
                "card_fields": card_fields, "sum_field": sum_field,
                "total_cards": len(rows), "columns": columns,
                "note": "列顺序=单选选项定义顺序；未分类列始终存在；"
                        "选项外旧值单列（kind=unknown）不丢卡；卡面空字段不显示；"
                        "只读，不改数据"}

    def _validate_kanban_move(self, table, row_id, stack_field, target_option):
        _fields, stack = self._kanban_stack_field(table, stack_field)
        row = self.get_row(table, row_id)
        if row is None:
            raise KeyError(f"行不存在: {row_id}")
        if target_option is not None and target_option not in stack["options"]:
            raise ValueError(
                f"目标选项不在 {stack_field} 定义内: {target_option!r}"
                f"（可选 {stack['options']}，或移到未分类清值）")
        if target_option is None and stack.get("required"):
            raise ValueError(f"字段 {stack_field} 必填，不能移到未分类清值")
        if target_option is not None and stack.get("unique"):
            dup = self.conn.execute(
                f"SELECT _id FROM {_q(table)} WHERE {_q(stack_field)}=? AND _id!=?",
                (target_option, row_id)).fetchone()
            if dup:
                raise ValueError(f"字段 {stack_field} 要求唯一，已有相同值: {target_option!r}")
        return row.get(stack_field)

    def preview_kanban_move(self, table, row_id, stack_field, target_option=None):
        """预览移卡（不改数据）：target_option=None 表示移到未分类（清值）。"""
        current = self._validate_kanban_move(table, row_id, stack_field, target_option)
        return {"table": table, "row_id": row_id, "stack_field": stack_field,
                "from": current, "to": target_option,
                "changed": current != target_option, "executed": False}

    def kanban_move(self, table, row_id, stack_field, target_option=None):
        """移卡=写回单选字段（target_option=None 清值进未分类），走 update_row
        校验与撤销历史，可 undo；目标非法先报错不落盘；已在目标列则不写、
        不污染撤销历史。"""
        plan = self.preview_kanban_move(table, row_id, stack_field, target_option)
        if plan["changed"]:
            self.update_row(table, row_id, {stack_field: target_option})
        plan["executed"] = True
        plan["note"] = ("已写回，可 undo 撤销" if plan["changed"]
                        else "已在目标列，未写数据")
        return plan

    # ---------- 日历（学 Airtable/NocoDB/Baserow Calendar） ----------
    def _calendar_fields(self, table, date_field, end_field=None, writable=False):
        """校验日历日期/结束字段。视图（writable=False）接受 date 字段与
        结果为日期字符串的公式字段（只读，如 datestr/dateadd/today）；
        改期（writable=True）只接受真 date 字段，公式只读不能写回明示报错。"""
        fields = self.list_fields(table)
        by_name = {f["name"]: f for f in fields}
        if end_field is not None and end_field == date_field:
            raise ValueError("结束日期字段不能与日期字段相同")
        for label, name in (("日期", date_field), ("结束日期", end_field)):
            if name is None:
                continue
            if name not in by_name:
                raise ValueError(f"字段不存在: {name}")
            f = by_name[name]
            if writable:
                if f["type"] != "date":
                    extra = ("公式字段只读、不能写回改期（日历视图可看公式日期）"
                             if f["type"] == "formula" else "不支持非日期字段改期")
                    raise ValueError(
                        f"改期{label}字段必须是日期（date），{name} 是 "
                        f"{FIELD_TYPES.get(f['type'], f['type'])}；{extra}")
            elif f["type"] not in ("date", "formula"):
                raise ValueError(
                    f"日历{label}字段必须是日期（date）或结果为日期字符串的公式字段，"
                    f"{name} 是 {FIELD_TYPES.get(f['type'], f['type'])}；"
                    "不支持文本/数字等字段（学 Airtable 须先有 date 字段）")
        return fields

    def calendar_view(self, table, date_field, end_field=None, month=None,
                      week=None, card_fields=None):
        """日历视图（只读不改数据）：默认当月月视图（周一起始、含前后月补位天
        并标 out_of_month），month='YYYY-MM' 指定月，week='YYYY-MM-DD' 显示
        含该日的一周（7 天）。给了 end_field 且 end>=start 时跨天展开到区间内
        每一天（卡片标 start/end/span_days/is_start/is_end，补位/截断处
        is_start/is_end 按真实起止算）；end<start 明示 invalid_range 计数不展开；
        无日期/空日期不进日历但计数 undated（学 Baserow 空 date 不出现、我们
        明示计数）；坏日期值计数 invalid 不崩；完全落在显示期外的有效记录计数
        outside。卡面默认除日期/结束字段外前 4 个字段、空字段不显示。"""
        fields = self._calendar_fields(table, date_field, end_field)
        names = [f["name"] for f in fields]
        if month is not None and week is not None:
            raise ValueError("--month 与 --week 只能选一个")
        if card_fields is None:
            card_fields = [n for n in names
                           if n not in (date_field, end_field)][:4]
        else:
            if isinstance(card_fields, str):
                card_fields = [x.strip() for x in card_fields.split(",") if x.strip()]
            card_fields = list(dict.fromkeys(card_fields or []))
            bad = [c for c in card_fields if c not in names]
            if bad:
                raise ValueError(f"卡面字段不存在: {bad}")
        today = date.today()
        if week is not None:
            anchor = _parse_calendar_value(week)
            if anchor is None:
                raise ValueError(f"--week 需要日期 YYYY-MM-DD，收到: {week!r}")
            grid_start = anchor - timedelta(days=anchor.weekday())
            grid_end = grid_start + timedelta(days=6)
            view, month_str = "week", None
            in_period = lambda d: grid_start <= d <= grid_end
        else:
            if month is None:
                y, m = today.year, today.month
            elif isinstance(month, (date, datetime)):
                y, m = month.year, month.month
            else:
                mm = re.fullmatch(r"(\d{4})-(\d{2})", str(month).strip())
                if not mm:
                    raise ValueError(f"--month 需要 YYYY-MM，收到: {month!r}")
                y, m = int(mm.group(1)), int(mm.group(2))
                try:
                    date(y, m, 1)
                except ValueError:
                    raise ValueError(f"--month 不是合法年月: {month!r}")
            first, last = date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
            grid_start = first - timedelta(days=first.weekday())
            grid_end = last + timedelta(days=6 - last.weekday())
            view, month_str = "month", f"{y:04d}-{m:02d}"
            in_period = lambda d: (d.year, d.month) == (y, m)
        days, by_date = [], {}
        d = grid_start
        while d <= grid_end:
            day = {"date": d.isoformat(), "weekday": d.weekday(),
                   "out_of_month": not in_period(d) if view == "month" else False,
                   "is_today": d == today, "count": 0, "cards": []}
            days.append(day); by_date[d] = day
            d += timedelta(days=1)
        rows = self.list_rows(table)
        undated_ids, invalid_ids, invalid_range_ids, outside_ids = [], [], [], []
        placed_ids = set()
        for r in rows:
            try:
                start = _parse_calendar_value(r.get(date_field))
                end = (_parse_calendar_value(r.get(end_field))
                       if end_field else None)
            except ValueError:
                invalid_ids.append(r["_id"]); continue
            if start is None:
                undated_ids.append(r["_id"]); continue
            if end is not None and end < start:
                invalid_range_ids.append(r["_id"]); continue
            span_end = end if end is not None else start
            lo, hi = max(start, grid_start), min(span_end, grid_end)
            if lo > hi:
                outside_ids.append(r["_id"]); continue
            placed_ids.add(r["_id"])
            face = {c: r.get(c) for c in card_fields
                    if not _is_empty_value(r.get(c))}
            cur = lo
            while cur <= hi:
                by_date[cur]["cards"].append({
                    "id": r["_id"], "fields": dict(face),
                    "start": start.isoformat(),
                    "end": end.isoformat() if end is not None else None,
                    "span_days": (span_end - start).days + 1,
                    "is_range": end is not None and end > start,
                    "is_start": cur == start, "is_end": cur == span_end})
                by_date[cur]["count"] += 1
                cur += timedelta(days=1)
        return {"table": table, "date_field": date_field, "end_field": end_field,
                "view": view, "month": month_str,
                "range_start": grid_start.isoformat(),
                "range_end": grid_end.isoformat(),
                "card_fields": card_fields, "total_records": len(rows),
                "placed_count": len(placed_ids), "days": days,
                "undated_count": len(undated_ids), "undated_ids": undated_ids,
                "invalid_count": len(invalid_ids), "invalid_ids": invalid_ids,
                "invalid_range_count": len(invalid_range_ids),
                "invalid_range_ids": invalid_range_ids,
                "outside_count": len(outside_ids), "outside_ids": outside_ids,
                "note": "周一起始；空日期不进日历但计数 undated；坏日期计数 "
                        "invalid；end<start 计数 invalid_range 不展开不猜；"
                        "卡面空字段不显示；只读，不改数据"}

    def _validate_calendar_move(self, table, row_id, date_field, to_date,
                                end_field=None, shift_end=False):
        fields = self._calendar_fields(table, date_field, end_field, writable=True)
        by_name = {f["name"]: f for f in fields}
        if shift_end and not end_field:
            raise ValueError("--shift-end 需要同时给 --end 结束日期字段")
        s = str(to_date).strip() if to_date is not None else ""
        try:
            target = date.fromisoformat(s) if len(s) == 10 else None
        except ValueError:
            target = None
        if target is None:
            raise ValueError(f"改期目标需要合法日期 YYYY-MM-DD，收到: {to_date!r}")
        row = self.get_row(table, row_id)
        if row is None:
            raise KeyError(f"行不存在: {row_id}")
        raw_from = row.get(date_field)
        try:
            current = _parse_calendar_value(raw_from)
        except ValueError:
            current = None  # 旧坏值：允许改期覆盖修复，但无法算平移天数
        delta = (target - current).days if current is not None else None
        end_from = row.get(end_field) if end_field else None
        end_to = end_from
        if end_field and shift_end and not _is_empty_value(end_from):
            try:
                end_cur = _parse_calendar_value(end_from)
            except ValueError:
                raise ValueError(
                    f"结束日期字段 {end_field} 现值不是合法日期: {end_from!r}，"
                    "无法平移，先修正再改期")
            if delta is None:
                raise ValueError(
                    f"日期字段 {date_field} 现值为空/不合法，无法算平移天数，"
                    "--shift-end 不能用（可不带 --shift-end 只改开始日期）")
            if current is not None and end_cur < current:
                raise ValueError(
                    f"原区间结束 {end_cur.isoformat()} 早于开始 "
                    f"{current.isoformat()}（invalid_range），平移保持跨度仍非法，"
                    "先修正区间再改期")
            end_to = (end_cur + timedelta(days=delta)).isoformat()
        for name, new_val in ((date_field, target.isoformat()),
                              (end_field, end_to if shift_end else None)):
            if name and new_val is not None and by_name[name].get("unique"):
                dup = self.conn.execute(
                    f"SELECT _id FROM {_q(table)} WHERE {_q(name)}=? AND _id!=?",
                    (new_val, row_id)).fetchone()
                if dup:
                    raise ValueError(
                        f"字段 {name} 要求唯一，已有相同值: {new_val!r}")
        return {"table": table, "row_id": row_id, "date_field": date_field,
                "from": raw_from, "to": target.isoformat(),
                "end_field": end_field, "end_from": end_from, "end_to": end_to,
                "shift_end": bool(shift_end), "delta_days": delta,
                "changed": raw_from != target.isoformat()
                           or (bool(shift_end) and end_from != end_to),
                "executed": False}

    def preview_calendar_move(self, table, row_id, date_field, to_date,
                              end_field=None, shift_end=False):
        """预览改期（不改数据）：明示旧→新，含 --shift-end 的结束日期平移结果。"""
        return self._validate_calendar_move(table, row_id, date_field, to_date,
                                            end_field, shift_end)

    def calendar_move(self, table, row_id, date_field, to_date,
                      end_field=None, shift_end=False):
        """改期=写回 date 字段（学 Airtable 拖卡改期写回 date 字段）；
        --shift-end 时结束日期按相同天数平移保持跨度（学拖 range 整体移动）。
        走 update_row 校验与撤销历史，可 undo；非法先报错不落盘；改到同一天
        不写、不污染历史。"""
        plan = self.preview_calendar_move(table, row_id, date_field, to_date,
                                          end_field, shift_end)
        if plan["changed"]:
            values = {date_field: plan["to"]}
            if shift_end and end_field and plan["end_from"] != plan["end_to"]:
                values[end_field] = plan["end_to"]
            self.update_row(table, row_id, values)
        plan["executed"] = True
        plan["note"] = ("已写回，可 undo 撤销" if plan["changed"]
                        else "已在目标日期，未写数据")
        return plan

    # ---------- 批量操作（先预览、后确认） ----------
    def preview_bulk_delete(self, table, filters=None, search=None):
        rows = self.list_rows(table, filters, search=search)
        return {"table": table, "count": len(rows), "row_ids": [r["_id"] for r in rows]}

    def bulk_delete(self, table, filters=None, search=None, confirmed=False):
        if not confirmed:
            raise PermissionError("批量删除需要确认（confirmed=True），可先 preview_bulk_delete 预览")
        ids = self.preview_bulk_delete(table, filters, search)["row_ids"]
        for rid in ids:
            before = self._raw_row(table, rid)
            self.conn.execute(f"DELETE FROM {_q(table)} WHERE _id=?", (rid,))
            self._record(table, rid, "delete", before, None)
        self.conn.commit()
        return len(ids)

    def preview_bulk_update(self, table, filters, values, search=None):
        self._prepare(table, values, for_update=True)  # 先校验值合法
        rows = self.list_rows(table, filters, search=search)
        return {"table": table, "count": len(rows), "row_ids": [r["_id"] for r in rows],
                "values": values}

    def bulk_update(self, table, filters, values, search=None, confirmed=False):
        if not confirmed:
            raise PermissionError("批量修改需要确认（confirmed=True），可先 preview_bulk_update 预览")
        ids = self.preview_bulk_update(table, filters, values, search)["row_ids"]
        for rid in ids:
            self.update_row(table, rid, values)
        return len(ids)

    # ---------- 重复侦测 + 合并（学 Airtable Dedupe / CRM 清洗思路） ----------
    def _validate_dedupe_args(self, table, fields, mode, threshold):
        self._require_table(table)
        if isinstance(fields, str):
            fields = [f.strip() for f in fields.split(",") if f.strip()]
        fields = list(fields or [])
        if not fields:
            raise ValueError("dedupe 至少要选一个字段（--fields 字段1,字段2）")
        if len(set(fields)) != len(fields):
            raise ValueError(f"dedupe 字段重复: {fields}")
        names = {f["name"] for f in self.list_fields(table)}
        bad = [f for f in fields if f not in names]
        if bad:
            raise ValueError(f"字段不存在: {table}.{bad}（现有 {sorted(names)}）")
        if mode not in _DEDUPE_MODES:
            raise ValueError(f"未知 dedupe 模式: {mode}（支持 {'/'.join(_DEDUPE_MODES)}）")
        try:
            threshold = float(threshold)
        except (TypeError, ValueError):
            raise ValueError(f"threshold 必须是 0-1 的数字: {threshold!r}")
        if not 0 < threshold <= 1:
            raise ValueError(f"threshold 必须在 (0, 1] 内: {threshold}")
        return fields, threshold

    def dedupe(self, table, fields, mode="exact", threshold=0.85):
        """重复记录侦测，只报告不改数据。多字段须全部相等（fuzzy 为全部达阈值）
        才同组；键字段全空的行不分组（全空不算重复）。
        exact=原值全等（大小写/空格敏感）；similar=归一化后全等（NFKC 全半角、
        casefold、trim、内部空白折叠）；fuzzy=归一化后逐字段相似度>=threshold，
        默认 0.85 保守，易误报（尤其短文本），只报告、永不自动合并。"""
        fields, threshold = self._validate_dedupe_args(table, fields, mode, threshold)
        rows = self.list_rows(table)
        candidates, empty_key_rows = [], 0
        for r in rows:
            if all(_is_empty_value(r.get(f)) for f in fields):
                empty_key_rows += 1
            else:
                candidates.append(r)
        groups = []  # list[list[row]]
        if mode in ("exact", "similar"):
            canon = _canonical_exact if mode == "exact" else _normalize_similar
            buckets = {}
            for r in candidates:
                buckets.setdefault(tuple(canon(r.get(f)) for f in fields), []).append(r)
            groups = [g for g in buckets.values() if len(g) > 1]
        else:  # fuzzy 非等价关系：两两比对 + 并查集连通分组（可能链式串组）
            parent = list(range(len(candidates)))
            def find(x):
                while parent[x] != x:
                    parent[x] = parent[parent[x]]; x = parent[x]
                return x
            for i in range(len(candidates)):
                for j in range(i + 1, len(candidates)):
                    if all(_fuzzy_field_ratio(candidates[i].get(f),
                                              candidates[j].get(f)) >= threshold
                           for f in fields):
                        parent[find(i)] = find(j)
            by_root = {}
            for i, r in enumerate(candidates):
                by_root.setdefault(find(i), []).append(r)
            groups = [g for g in by_root.values() if len(g) > 1]
        groups.sort(key=lambda g: min(r["_id"] for r in g))
        out_groups = []
        for g in groups:
            g = sorted(g, key=lambda r: r["_id"])
            entry = {"key": {f: g[0].get(f) for f in fields},
                     "row_ids": [r["_id"] for r in g], "count": len(g),
                     "records": [{"_id": r["_id"],
                                  **{f: r.get(f) for f in fields}} for r in g]}
            if mode == "fuzzy":
                ratios = [min(_fuzzy_field_ratio(a.get(f), b.get(f)) for f in fields)
                          for i, a in enumerate(g) for b in g[i + 1:]]
                entry["min_pair_similarity"] = round(min(ratios), 4) if ratios else 1.0
            out_groups.append(entry)
        notes = {
            "exact": "原值全等才同组（大小写/空格/全半角敏感）；只报告不改数据。",
            "similar": "归一化后全等才同组（NFKC 全半角统一、casefold 大小写、"
                       "trim、内部空白折叠）；只报告不改数据。",
            "fuzzy": f"归一化后逐字段相似度>={threshold} 才同组；fuzzy 查错别字但"
                     "易误报、可能链式串组，只报告不改数据，合并前请逐组人工核对。",
        }
        return {"table": table, "fields": fields, "mode": mode,
                "threshold": threshold if mode == "fuzzy" else None,
                "total_rows": len(rows), "empty_key_rows": empty_key_rows,
                "group_count": len(out_groups),
                "row_count": sum(g["count"] for g in out_groups),
                "groups": out_groups,
                "note": notes[mode] + "键字段全空的行不分组（全空不算重复）。"}

    def _dedupe_merge_plan(self, table, fields, mode, threshold, keep):
        if keep not in _DEDUPE_KEEPS:
            raise ValueError(f"未知 keep 策略: {keep}（支持 {'/'.join(_DEDUPE_KEEPS)}）")
        report = self.dedupe(table, fields, mode, threshold)
        all_fields = self.list_fields(table)
        writable = [f for f in all_fields if f["type"] != "formula"]
        formula_names = [f["name"] for f in all_fields if f["type"] == "formula"]
        by_id = {r["_id"]: r for r in self.list_rows(table)}
        def completeness(r):
            return sum(1 for f in writable if not _is_empty_value(r.get(f["name"])))
        def pick_survivor(group_rows):
            if keep == "first":
                return min(group_rows, key=lambda r: r["_id"])
            if keep == "newest":  # 最近更新（无则创建时间），并列取 id 大者
                return max(group_rows, key=lambda r: (
                    r.get("_updated_at") or r.get("_created_at") or "", r["_id"]))
            return max(group_rows, key=lambda r: (  # most-complete，并列取最近更新
                completeness(r), r.get("_updated_at") or r.get("_created_at") or "",
                -r["_id"]))
        plan_groups = []
        for g in report["groups"]:
            group_rows = [by_id[i] for i in g["row_ids"]]
            survivor = pick_survivor(group_rows)
            losers = sorted((r for r in group_rows if r["_id"] != survivor["_id"]),
                            key=lambda r: r["_id"])
            fill, conflicts, final = {}, [], {}
            for f in writable:
                name = f["name"]
                sval = survivor.get(name)
                final[name] = sval
                if f["type"] == "multi":  # 多选并集，不算冲突
                    merged = list(sval or [])
                    added_from = []
                    for loser in losers:
                        for item in (loser.get(name) or []):
                            if item not in merged:
                                merged.append(item); added_from.append(loser["_id"])
                    if merged != list(sval or []):
                        fill[name] = {"value": merged,
                                      "from_ids": sorted(set(added_from))}
                        final[name] = merged
                    continue
                if _is_empty_value(sval):
                    for loser in losers:  # 非空字段并入幸存者，取 id 最小者
                        if not _is_empty_value(loser.get(name)):
                            fill[name] = {"value": loser.get(name),
                                          "from_ids": [loser["_id"]]}
                            final[name] = loser.get(name)
                            break
                else:
                    discarded = [{"id": loser["_id"], "value": loser.get(name)}
                                 for loser in losers
                                 if not _is_empty_value(loser.get(name))
                                 and _canonical_exact(loser.get(name))
                                 != _canonical_exact(sval)]
                    if discarded:  # 冲突保留幸存者值并明示丢弃值
                        conflicts.append({"field": name, "kept_value": sval,
                                          "discarded": discarded})
            plan_groups.append({
                "key": g["key"], "survivor_id": survivor["_id"],
                "delete_ids": [r["_id"] for r in losers],
                "fill": fill, "conflicts": conflicts, "_final": final})
        # 唯一约束预检：按合并后最终状态查（将删行不算占用；组外行/其他幸存者算）
        delete_all = {i for g in plan_groups for i in g["delete_ids"]}
        survivor_final = {g["survivor_id"]: g["_final"] for g in plan_groups}
        unique_conflicts = []
        for f in writable:
            if not f.get("unique"):
                continue
            name = f["name"]
            seen = {}
            for rid, r in by_id.items():
                if rid in delete_all:
                    continue
                v = survivor_final.get(rid, r).get(name)
                if _is_empty_value(v):
                    continue
                key = _canonical_exact(v)
                if key in seen:
                    # 只拦合并新造成的冲突（幸存者并入该字段所致）；
                    # 老数据既有重复不连累无关合并
                    fills = {g["survivor_id"]: g["fill"] for g in plan_groups}
                    if name in fills.get(rid, {}) or name in fills.get(seen[key], {}):
                        unique_conflicts.append({"field": name, "value": v,
                                                 "row_ids": [seen[key], rid]})
                else:
                    seen[key] = rid
        for g in plan_groups:
            g.pop("_final")
        return {"table": table, "fields": report["fields"], "mode": mode,
                "threshold": report["threshold"], "keep": keep,
                "group_count": len(plan_groups),
                "delete_count": len(delete_all),
                "groups": plan_groups,
                "formula_fields_excluded": formula_names,
                "unique_conflicts": unique_conflicts,
                "note": "永不自动合并：先预览确认再执行；执行时先写幸存者再删其余；"
                        "只合并可写字段，公式字段不参与合并写回（合并后按公式重算）；"
                        "冲突字段保留幸存者值；合并走现有撤销历史，逐条 undo 可逆序"
                        "恢复（非一键整批撤销）。"}

    def preview_dedupe_merge(self, table, fields, mode="exact", threshold=0.85,
                             keep="most-complete"):
        """合并预览：每组幸存者/将并入的非空字段/冲突（保留幸存者）/将删除 id。
        不改任何数据。keep: first|newest|most-complete。"""
        plan = self._dedupe_merge_plan(table, fields, mode, threshold, keep)
        plan["executed"] = False
        return plan

    def dedupe_merge(self, table, fields, mode="exact", threshold=0.85,
                     keep="most-complete", confirmed=False):
        """执行合并（需确认）。单事务：先写幸存者、再删其余，并逐行记撤销历史；
        唯一约束冲突或任一校验失败整批回滚，不留半成品。"""
        if not confirmed:
            raise PermissionError(
                "合并重复记录需要确认（confirmed=True），可先 preview_dedupe_merge 预览")
        plan = self._dedupe_merge_plan(table, fields, mode, threshold, keep)
        if plan["unique_conflicts"]:
            raise ValueError(
                f"唯一约束冲突，合并已取消（未改任何数据）: {plan['unique_conflicts']}")
        field_map = {f["name"]: f for f in self.list_fields(table)}
        # 先全量校验并入值合法，再动手写（事务内再兜底回滚）
        coerced_fills = {}
        for g in plan["groups"]:
            coerced_fills[g["survivor_id"]] = {
                name: self._coerce(field_map[name], info["value"])
                for name, info in g["fill"].items()}
        try:
            for g in plan["groups"]:
                sid = g["survivor_id"]
                coerced = coerced_fills[sid]
                if coerced:  # 先写幸存者
                    before = self._raw_row(table, sid)
                    self.conn.execute(
                        f"UPDATE {_q(table)} SET "
                        f"{','.join(_q(c) + '=?' for c in coerced)},_updated_at=? "
                        f"WHERE _id=?",
                        list(coerced.values()) + [_now(), sid])
                    self._record(table, sid, "update", before,
                                 self._raw_row(table, sid))
                for rid in g["delete_ids"]:  # 再删其余
                    before = self._raw_row(table, rid)
                    self.conn.execute(f"DELETE FROM {_q(table)} WHERE _id=?", (rid,))
                    self._record(table, rid, "delete", before, None)
            self.conn.commit()
        except Exception:
            self.conn.rollback(); raise
        plan["executed"] = True
        plan["merged_groups"] = plan["group_count"]
        plan["deleted_rows"] = plan["delete_count"]
        return plan

    # ---------- 视图 ----------
    def save_view(self, name, table, filters=None, sort=None):
        self._require_table(table)
        self.list_rows(table, filters, sort, limit=0)  # 校验筛选/排序合法再保存
        self.conn.execute("INSERT OR REPLACE INTO _puppy_views VALUES(?,?,?,?)",
                          (name, table, json.dumps(filters or [], ensure_ascii=False),
                           json.dumps(sort, ensure_ascii=False)))
        self.conn.commit()

    def list_views(self, table=None):
        q = "SELECT * FROM _puppy_views" + (" WHERE tbl=? ORDER BY name" if table else " ORDER BY name")
        args = (table,) if table else ()
        return [{"name": r["name"], "table": r["tbl"],
                 "filters": json.loads(r["filters"]), "sort": json.loads(r["sort"])}
                for r in self.conn.execute(q, args)]

    def apply_view(self, name):
        r = self.conn.execute("SELECT * FROM _puppy_views WHERE name=?", (name,)).fetchone()
        if not r:
            raise KeyError(f"视图不存在: {name}")
        return self.list_rows(r["tbl"], json.loads(r["filters"]), json.loads(r["sort"]))

    def delete_view(self, name, confirmed=False):
        if not confirmed:
            raise PermissionError("删除视图需要确认")
        cur = self.conn.execute("DELETE FROM _puppy_views WHERE name=?", (name,))
        self.conn.commit()
        if cur.rowcount == 0:
            raise KeyError(f"视图不存在: {name}")

    # ---------- CSV ----------
    def export_csv(self, table, path=None, filters=None, sort=None, search=None):
        fields = [f["name"] for f in self.list_fields(table)]
        buf = io.StringIO(); w = csv.writer(buf); w.writerow(fields)
        for r in self.list_rows(table, filters, sort, search=search):
            w.writerow([_csv_cell(r.get(f)) for f in fields])
        text = buf.getvalue()
        if path:
            Path(path).write_text(text, encoding="utf-8-sig")
        return text

    def import_csv(self, table, path=None, text=None, dry_run=False, infer_types=True):
        """导入到新表（自动推断数字/日期/勾选类型）或已有表（按表头匹配）。
        dry_run=True 只预览：行数/推断类型/逐行错误，不写库。
        正式导入先全量校验，任一行出错整批不导入（不留残行）。"""
        if text is None:
            text = Path(path).read_text(encoding="utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        headers = [h.strip() if h else h for h in (reader.fieldnames or [])]
        if not headers or any(not h for h in headers):
            raise ValueError("CSV 缺少表头或有空列名")
        if len(headers) != len(set(headers)):
            raise ValueError(f"CSV 表头重复: {headers}")
        raw_rows = [{(k.strip() if k else k): v for k, v in r.items() if k is not None}
                    for r in reader]
        exists = table in self.list_tables()
        inferred = {}
        if not exists:
            for h in headers:
                inferred[h] = _infer_type([r.get(h) for r in raw_rows]) if infer_types else "text"
        known = {f["name"]: f for f in self.list_fields(table)} if exists else \
            {h: {"name": h, "type": inferred[h], "options": []} for h in headers}
        unknown_headers = [h for h in headers if h not in known]
        errors, prepared = [], []
        for i, r in enumerate(raw_rows, start=2):  # 第 1 行是表头
            vals = {k: v for k, v in r.items() if k in known}
            try:
                for k, v in vals.items():
                    self._coerce(known[k], v)
                prepared.append(vals)
            except ValueError as e:
                errors.append({"line": i, "error": str(e)})
        preview = {"table": table, "new_table": not exists, "headers": headers,
                   "inferred_types": inferred, "unknown_headers": unknown_headers,
                   "rows": len(raw_rows), "errors": errors}
        if dry_run:
            return preview
        if errors:
            raise ValueError(f"CSV 有 {len(errors)} 行不合法，未导入任何行；首个错误: "
                             f"第{errors[0]['line']}行 {errors[0]['error']}")
        if not exists:
            self.create_table(table, [(h, inferred[h]) for h in headers])
        for vals in prepared:
            self.add_row(table, vals)
        return len(prepared)

    # ---------- JSON 整库导出/导入 + 备份恢复 ----------
    def export_json(self, table=None, path=None):
        tables = [table] if table else self.list_tables()
        data = {"format": "puppy-db", "version": 1, "exported_at": _now(), "tables": []}
        for t in tables:
            fields = self.list_fields(t)
            rows = [{f["name"]: r.get(f["name"]) for f in fields if f["type"] != "formula"}
                    for r in self.list_rows(t)]
            data["tables"].append({"name": t, "fields": fields, "rows": rows,
                                   "views": self.list_views(t)})
        if path:
            Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
        return data

    def import_json(self, data=None, path=None, text=None, mode="skip",
                    dry_run=False, confirmed=False):
        """mode: skip=已有表跳过 / append=已有表追加行 / replace=覆盖已有表（需 confirmed）。
        dry_run 只预览不写库。"""
        if mode not in ("skip", "append", "replace"):
            raise ValueError("mode 只能是 skip/append/replace")
        if data is None:
            data = json.loads(text if text is not None
                              else Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("format") != "puppy-db" \
                or not isinstance(data.get("tables"), list):
            raise ValueError("不是小狗数据库导出的 JSON（缺 format/tables）")
        plan = []
        for t in data["tables"]:
            exists = t["name"] in self.list_tables()
            action = ("create" if not exists else
                      {"skip": "skip", "append": "append", "replace": "replace"}[mode])
            plan.append({"table": t["name"], "action": action,
                         "fields": len(t.get("fields", [])), "rows": len(t.get("rows", []))})
        if dry_run:
            return {"mode": mode, "plan": plan}
        if mode == "replace" and any(p["action"] == "replace" for p in plan) and not confirmed:
            raise PermissionError("覆盖已有表格需要确认（confirmed=True），可先 dry_run 预览")
        result = []
        for t, p in zip(data["tables"], plan):
            if p["action"] == "skip":
                result.append({**p, "imported": 0}); continue
            if p["action"] == "replace":
                self.drop_table(t["name"], confirmed=True)
            if p["action"] in ("create", "replace"):
                specs = []
                for f in t["fields"]:
                    e = {"options": f.get("options", []), "formula": f.get("formula", ""),
                         "required": f.get("required", False), "unique": f.get("unique", False)}
                    if "default" in f:
                        e["default"] = f["default"]
                    specs.append((f["name"], f["type"], e))
                self.create_table(t["name"], specs)
                for v in t.get("views", []):
                    try:
                        self.save_view(v["name"], t["name"], v.get("filters"), v.get("sort"))
                    except (ValueError, KeyError):
                        pass
            n = 0
            for r in t.get("rows", []):
                self.add_row(t["name"], r); n += 1
            result.append({**p, "imported": n})
        return {"mode": mode, "plan": result}

    def backup(self, path, overwrite=False):
        """用 SQLite 在线备份 API 备份整库文件；目标已存在需 overwrite=True。"""
        dest = Path(path)
        if dest.exists() and not overwrite:
            raise FileExistsError(f"备份文件已存在: {path}（overwrite=True 才覆盖）")
        dest.parent.mkdir(parents=True, exist_ok=True)
        target = sqlite3.connect(str(dest))
        try:
            self.conn.backup(target)
        finally:
            target.close()
        return str(dest)

    def restore(self, path, confirmed=False):
        """从备份文件恢复整库（危险：覆盖当前库）。先校验完整性，需 confirmed。"""
        if not confirmed:
            raise PermissionError("恢复备份会覆盖当前数据库，需要确认（confirmed=True）")
        if self.path == ":memory:":
            raise ValueError("内存数据库不能恢复文件备份")
        src = Path(path)
        if not src.exists():
            raise FileNotFoundError(f"备份文件不存在: {path}")
        if src.resolve() == Path(self.path).resolve():
            raise ValueError("备份文件不能是当前数据库本身")
        check = sqlite3.connect(f"file:{src}?mode=ro", uri=True)
        try:
            ok = check.execute("PRAGMA integrity_check").fetchone()[0]
            has = check.execute("SELECT name FROM sqlite_master WHERE type='table' "
                                "AND name='_puppy_tables'").fetchone()
        except sqlite3.DatabaseError as e:
            raise ValueError(f"备份文件不是有效的 SQLite 数据库: {e}")
        finally:
            check.close()
        if ok != "ok" or not has:
            raise ValueError("备份文件完整性校验失败或不是小狗数据库备份")
        self.conn.close()
        data = src.read_bytes()
        Path(self.path).write_bytes(data)
        self.conn = sqlite3.connect(self.path)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()
        return {"restored_from": str(src), "tables": self.list_tables()}

    def integrity_check(self):
        ok = self.conn.execute("PRAGMA integrity_check").fetchone()[0]
        return {"ok": ok == "ok", "detail": ok,
                "tables": {t: self.count_rows(t) for t in self.list_tables()}}

    def vacuum(self):
        self.conn.execute("VACUUM"); self.conn.commit()
        return self.integrity_check()

# ---------------- 辅助 ----------------
def _display(v):
    if v is None: return ""
    if isinstance(v, list): return ";".join(str(x) for x in v)
    if v is True: return "是"
    if v is False: return "否"
    return str(v)

def _csv_cell(v):
    return _display(v)

def _sort_key(v):
    if isinstance(v, bool):
        return (0, float(v), "")
    if isinstance(v, (int, float)):
        return (0, float(v), "")
    if isinstance(v, list):
        return (1, 0.0, ";".join(str(x) for x in v))
    return (1, 0.0, str(v))

def _infer_type(values):
    vals = [str(v).strip() for v in values if v not in (None, "")]
    if not vals:
        return "text"
    if all(v in ("是", "否", "true", "false", "True", "False") for v in vals):
        return "checkbox"
    def is_num(v):
        try: return math.isfinite(float(v))
        except ValueError: return False
    if all(is_num(v) for v in vals):
        return "number"
    def is_date(v):
        try: return len(v) == 10 and bool(date.fromisoformat(v))
        except ValueError: return False
    if all(is_date(v) for v in vals):
        return "date"
    return "text"

def _match(actual, op, expected):
    if op not in _OPS:
        raise ValueError(f"未知筛选操作: {op}")
    if op == "empty":
        return actual in (None, "", [])
    if op == "not_empty":
        return actual not in (None, "", [])
    if actual is None:
        return False
    if op == "in":
        opts = expected if isinstance(expected, (list, tuple)) else \
            [x.strip() for x in str(expected).split(",")]
        if isinstance(actual, list):
            return any(str(a) in [str(o) for o in opts] for a in actual)
        return str(actual) in [str(o) for o in opts]
    if op == "contains":
        if isinstance(actual, list):
            return str(expected) in [str(a) for a in actual]
        return str(expected).lower() in _display(actual).lower()
    if op == "starts_with":
        return _display(actual).lower().startswith(str(expected).lower())
    try:
        a, e = float(actual), float(expected)
        if isinstance(actual, bool) or isinstance(expected, bool):
            raise ValueError
    except (TypeError, ValueError):
        a, e = _display(actual), _display(expected)
    return {"eq": a == e, "ne": a != e, "gt": a > e, "lt": a < e,
            "gte": a >= e, "lte": a <= e}[op]

def demo_db(path=":memory:"):
    db = Database(path)
    db.create_table("商品", [("名称", "text", {"required": True}),
                             ("单价", "number"), ("数量", "number"),
                             ("状态", "select", {"options": ["在售", "下架"]}),
                             ("标签", "multi", {"options": ["热销", "新品", "清仓"]}),
                             ("上架日", "date"), ("推荐", "checkbox"),
                             ("评分", "rating"),
                             ("总价", "formula", {"formula": "{单价} * {数量}"}),
                             ("折后价", "formula",
                              {"formula": "if({数量} >= 20, {总价} * 0.9, {总价})"})])
    db.add_row("商品", {"名称": "苹果", "单价": 5, "数量": 10, "状态": "在售",
                        "标签": ["热销"], "上架日": "2026-12-01", "推荐": True, "评分": 5})
    db.add_row("商品", {"名称": "香蕉", "单价": 3, "数量": 20, "状态": "在售",
                        "标签": ["热销", "新品"], "上架日": "2026-12-02", "推荐": False, "评分": 4})
    db.add_row("商品", {"名称": "旧货", "单价": 1, "数量": 2, "状态": "下架",
                        "标签": ["清仓"], "上架日": "2026-11-01", "推荐": False, "评分": 2})
    return db
