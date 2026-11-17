"""질문 속 날짜 표현을 (시작일, 종료일) 필터로 바꾼다. 규칙 기반."""
import calendar
import re
from datetime import date, timedelta


def _month_range(y: int, m: int):
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def _shift_month(d: date, delta: int):
    idx = d.year * 12 + d.month - 1 + delta
    return idx // 12, idx % 12 + 1


def parse_date_range(q: str, today: date | None = None) -> tuple[date, date] | None:
    today = today or date.today()
    low = q.lower()
    m = re.search(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})", q)
    if m:
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            return d, d
        except ValueError:
            pass
    m = re.search(r"(?:(\d{4})년\s*)?(\d{1,2})월\s*(\d{1,2})일", q)
    if m:
        y = int(m.group(1)) if m.group(1) else today.year
        try:
            d = date(y, int(m.group(2)), int(m.group(3)))
            if not m.group(1) and d > today:
                d = d.replace(year=y - 1)
            return d, d
        except ValueError:
            pass
    m = re.search(r"최근\s*(\d+)\s*(일|주|개월|달)|last\s+(\d+)\s+(day|week|month)s?", low)
    if m:
        n = int(m.group(1) or m.group(3))
        unit = m.group(2) or m.group(4)
        days = n * {"일": 1, "day": 1, "주": 7, "week": 7}.get(unit, 30)
        return today - timedelta(days=days), today
    if re.search(r"오늘|today", low):
        return today, today
    if re.search(r"어제|yesterday", low):
        return today - timedelta(days=1), today - timedelta(days=1)
    wk = today - timedelta(days=today.weekday())
    if re.search(r"지난\s?주|저번\s?주|last week", low):
        return wk - timedelta(days=7), wk - timedelta(days=1)
    if re.search(r"이번\s?주|금주|this week", low):
        return wk, wk + timedelta(days=6)
    if re.search(r"지난\s?달|저번\s?달|전월|last month", low):
        return _month_range(*_shift_month(today, -1))
    if re.search(r"이번\s?달|이달|금월|this month", low):
        return _month_range(today.year, today.month)
    m = re.search(r"(\d{4})년\s*(\d{1,2})월", q)
    if m and 1 <= int(m.group(2)) <= 12:
        return _month_range(int(m.group(1)), int(m.group(2)))
    m = re.search(r"(?<!\d)(\d{1,2})월(?!\s*\d{1,2}일)", q)
    if m and 1 <= int(m.group(1)) <= 12:
        mon = int(m.group(1))
        y = today.year if mon <= today.month else today.year - 1  # 아직 오지 않은 달은 작년으로 본다
        return _month_range(y, mon)
    m = re.search(r"(\d{4})년", q)
    if m:
        return date(int(m.group(1)), 1, 1), date(int(m.group(1)), 12, 31)
    if re.search(r"작년|지난\s?해|last year", low):
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    if re.search(r"올해|금년|this year", low):
        return date(today.year, 1, 1), date(today.year, 12, 31)
    return None
