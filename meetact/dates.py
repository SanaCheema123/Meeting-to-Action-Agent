"""Deadlines said in English, Roman Urdu or Urdu, turned into calendar dates relative to the meeting day."""
import re
from datetime import date, timedelta

URDU_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")
WEEKDAYS = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6,
            "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
            "peer": 0, "pir": 0, "mangal": 1, "budh": 2, "jumerat": 3, "jumeraat": 3, "jumma": 4, "juma": 4,
            "jummah": 4, "saturday ": 5, "itwar": 6, "itwaar": 6,
            "پیر": 0, "منگل": 1, "بدھ": 2, "جمعرات": 3, "جمعہ": 4, "اتوار": 6}
MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"], 1)}
MONTHS.update({m[:3]: i for m, i in list(MONTHS.items())})
MONTHS.update({"جنوری": 1, "فروری": 2, "مارچ": 3, "اپریل": 4, "مئی": 5, "جون": 6, "جولائی": 7, "اگست": 8,
               "ستمبر": 9, "اکتوبر": 10, "نومبر": 11, "دسمبر": 12})


def _next_weekday(day, wd, strictly_after=True):
    delta = (wd - day.weekday()) % 7
    if delta == 0 and strictly_after:
        delta = 7
    return day + timedelta(days=delta)


def _month_end(day):
    nxt = date(day.year + (day.month == 12), 1 if day.month == 12 else day.month + 1, 1)
    return nxt - timedelta(days=1)


def resolve(text, meeting_day):
    """(date, phrase) for the first deadline in the text, or (None, None)."""
    t = " " + str(text).translate(URDU_DIGITS).lower() + " "
    d = meeting_day
    # explicit dates: 15 January, January 15, 15/1, 2027-01-15
    m = re.search(r"\b(20\d\d)-(\d{1,2})-(\d{1,2})\b", t)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3])), m[0]
        except ValueError:
            pass
    names = "|".join(sorted(MONTHS, key=len, reverse=True))
    m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({names})\b", t) or re.search(rf"({names})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", t)
    if m:
        a, b = m.groups()
        day_n, month = (int(a), MONTHS[b]) if a.isdigit() else (int(b), MONTHS[a])
        try:
            found = date(d.year, month, day_n)
            if found < d:
                found = date(d.year + 1, month, day_n)
            return found, m[0].strip()
        except ValueError:
            pass
    rules = [
        (r"\b(today|aaj|eod|end of (?:the )?day)\b|آج", lambda: d),
        (r"\b(day after tomorrow|parson)\b|پرسوں", lambda: d + timedelta(days=2)),
        (r"\b(tomorrow|kal)\b|\bکل\b", lambda: d + timedelta(days=1)),
        (r"\b(end of (?:the )?week|week ke end|hafte ke aakhir)\b|ہفتے کے آخر", lambda: _next_weekday(d, 4, False)),
        (r"\b(next week|agle hafte|aglay hafte|agle week)\b|اگلے ہفتے", lambda: _next_weekday(d, 0) + timedelta(days=4)),
        (r"\b(end of (?:the )?month|month end|mahine ke aakhir|month ke end)\b|مہینے کے آخر", lambda: _month_end(d)),
        (r"\b(next month|agle mahine)\b|اگلے مہینے", lambda: _month_end(_month_end(d) + timedelta(days=1))),
        (r"\b(in|within) (\d{1,2}) days?\b|\b(\d{1,2}) din (?:mein|main)\b", None),
        (r"\b(in|within) (\d{1,2}) weeks?\b|\b(\d{1,2}) hafton? (?:mein|main)\b", None),
    ]
    for pattern, fn in rules:
        m = re.search(pattern, t)
        if not m:
            continue
        if fn:
            return fn(), m[0].strip()
        n = int(next(g for g in m.groups() if g and g.isdigit()))
        return d + timedelta(days=n * (7 if "week" in m[0] or "haft" in m[0] else 1)), m[0].strip()
    wd_names = "|".join(sorted(WEEKDAYS, key=len, reverse=True))
    m = re.search(rf"(?:next |agle |اگلے )?(?<![a-z])({wd_names})(?![a-z])", t)
    if m:
        found = _next_weekday(d, WEEKDAYS[m[1]])
        return found, m[0].strip()
    return None, None
