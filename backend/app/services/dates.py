"""Date and time phrases in English, Hindi and Hinglish.

"kal" means both yesterday and tomorrow; for appointments it is always tomorrow. Every
booking is read back to the customer for confirmation, so a misreading is never final.
"""
import re
from datetime import date, time, timedelta

from app.services.language import DEVANAGARI_DIGITS

WEEKDAYS = [
    r"monday|mon|somvar|somwar|सोमवार", r"tuesday|tues|tue|mangalvar|mangalwar|मंगलवार",
    r"wednesday|wed|budhvar|budhwar|बुधवार", r"thursday|thurs|thu|guruvar|guruwar|veervar|गुरुवार|गुरूवार|वीरवार",
    r"friday|fri|shukravar|shukrawar|शुक्रवार", r"saturday|sat|shanivar|shaniwar|शनिवार",
    r"sunday|ravivar|raviwar|itvaar|itwar|रविवार|इतवार",
]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
HINDI_MONTHS = ["जनवरी", "फरवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
MONTH_PATTERN = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*|(" + "|".join(HINDI_MONTHS) + ")"

MORNING = r"morning|subah|सुबह"
AFTERNOON = r"afternoon|dopahar|dopeher|दोपहर"
EVENING = r"evening|shaam|sham|शाम"
NIGHT = r"night|raat|रात"


def _word(pattern: str) -> str:
    return rf"(?<!\w)(?:{pattern})(?!\w)"


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _future(day: int, month: int, today: date) -> date | None:
    found = _safe_date(today.year, month, day)
    if found and found < today:
        found = _safe_date(today.year + 1, month, day)
    return found


def parse_date(message: str, today: date) -> date | None:
    value = message.lower().translate(DEVANAGARI_DIGITS)
    if found := re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", value):
        return _safe_date(*map(int, found.groups()))
    if found := re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", value):  # day first
        day, month, year = found.groups()
        if year:
            return _safe_date(int(year) + (2000 if len(year) == 2 else 0), int(month), int(day))
        if 1 <= int(month) <= 12:
            return _future(int(day), int(month), today)
    if found := re.search(rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s+)?(?:{MONTH_PATTERN})", value):
        return _future(int(found[1]), _month(found[2], found[3]), today)
    if found := re.search(rf"(?:{MONTH_PATTERN})\s*(\d{{1,2}})(?!\d)", value):
        return _future(int(found[3]), _month(found[1], found[2]), today)
    if re.search(_word("day after tomorrow|parso|parson|परसों|परसो"), value):
        return today + timedelta(days=2)
    if re.search(_word("tomorrow|tomorow|tmrw|tmr|kal|कल"), value):
        return today + timedelta(days=1)
    if re.search(_word("today|tonight|aaj|aj|आज"), value):
        return today
    for index, names in enumerate(WEEKDAYS):
        if re.search(_word(names), value):
            return today + timedelta(days=(index - today.weekday()) % 7 or 7)
    return None


def _month(english: str | None, hindi: str | None) -> int:
    return MONTHS.index(english) + 1 if english else HINDI_MONTHS.index(hindi) + 1


def parse_time(message: str) -> time | None:
    value = message.lower().translate(DEVANAGARI_DIGITS)
    part = next((name for name, words in (("am", MORNING), ("noon", AFTERNOON), ("pm", EVENING), ("night", NIGHT))
                 if re.search(_word(words), value)), None)
    if found := re.search(r"(?<!\d)(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m\.?|p\.?m\.?)(?!\w)", value):
        hour, minute, suffix = int(found[1]), int(found[2] or 0), found[3][0]
        if not 1 <= hour <= 12 or minute > 59:
            return None
        return time(hour % 12 + (12 if suffix == "p" else 0), minute)
    found = re.search(r"(?<![\d/-])(\d{1,2}):(\d{2})(?!\d)", value)
    found = found or re.search(r"(?<![\d/-])(\d{1,2})()\s*(?:baje|bje|बजे|o'?clock)", value)
    found = found or re.search(r"(?:\bat|\bby|\baround)\s+(\d{1,2})()(?![\d/:-])", value)
    if not found and part:
        found = re.search(rf"(?:{MORNING}|{AFTERNOON}|{EVENING}|{NIGHT})\s*(\d{{1,2}})()(?!\d)", value)
    if found:
        hour, minute = int(found[1]), int(found[2] or 0)
        if hour > 23 or minute > 59:
            return None
        if hour <= 12:
            if part == "am":
                hour %= 12
            elif part in ("noon", "pm", "night"):
                hour = hour % 12 + 12
            elif 1 <= hour <= 7:  # "5 baje" at a daytime business means 5 PM
                hour += 12
        return time(hour % 24, minute)
    if re.search(_word("noon"), value):
        return time(12)
    return None


def parse_day_part(message: str) -> str | None:
    value = message.lower()
    for name, words in (("morning", MORNING), ("afternoon", AFTERNOON), ("evening", f"{EVENING}|{NIGHT}")):
        if re.search(_word(words), value):
            return name
    return None


DAY_PARTS = {"morning": (0, 12), "afternoon": (12, 17), "evening": (17, 24)}
