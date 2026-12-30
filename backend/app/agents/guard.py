"""Checks model-written replies before they are sent. A reply that fails is replaced, never edited."""
import re
from decimal import Decimal, InvalidOperation

from app.services.language import DEVANAGARI_DIGITS

NUMBER = r"(\d[\d,]*(?:\.\d+)?)\s*(k\b|thousand|hazaa?r|हज़ार|हजार|lakhs?|लाख)?"
CURRENCY = r"(?:₹|\brs\.?|\binr\b|\$|\busd\b|€|\beur\b|£|\bgbp\b|\brupees?\b|\brupaye\b|\brupay\b|रुपये|रुपए|रु\.?|\bdollars?\b|\beuros?\b|\bpounds?\b)"
MONEY = re.compile(rf"{CURRENCY}\s*{NUMBER}|{NUMBER}\s*(?:/-|{CURRENCY})", re.I)
RANGE = re.compile(rf"{CURRENCY}\s*\d[\d,.]*\s*(?:-|–|to|se)\s*{NUMBER}", re.I)
BARE = re.compile(r"(?<![\w.,:/-])(\d[\d,]*(?:\.\d+)?)(?![\w:/-])")
CLOCK = re.compile(r"(?<!\d)(\d{1,2})(?:[:.](\d{2}))?\s*(a\.?m|p\.?m)\b|(?<!\d)(\d{1,2}):(\d{2})(?!\d)|(?<!\d)(\d{1,2})\s*(?:baje|बजे)", re.I)
FALSE_ACTION = re.compile(
    r"\b(?:i(?:'ve| have)|we(?:'ve| have)|has been|is|are)\s+(?:now\s+|successfully\s+)?(?:booked|confirmed|rescheduled|cancelled|canceled)\b|"
    r"\b(?:book|confirm|cancel|reschedule)\s+(?:ho gaya|ho gya|kar diya|kar di)\b|(?:बुक|कन्फर्म|रद्द) (?:हो गया|कर दिया)", re.I)
FALSE_SLOT = re.compile(r"\b(?:slots?|appointments?|openings?)\b.{0,30}\b(?:available|free|open)\b|"
                        r"\b(?:available|free|open)\b.{0,15}\b(?:slots?|appointments?)\b|स्लॉट.{0,20}(?:उपलब्ध|खाली)", re.I)
FREE = re.compile(r"\b(?:free of (?:cost|charge)|for free|complimentary|muft)\b|\bis free\b|मुफ़्त|मुफ्त|निःशुल्क", re.I)
SCALE = {"k": 1000, "l": 100000, "ल": 100000}


def _amount(value: str, unit: str | None = None) -> Decimal | None:
    try:
        amount = Decimal(value.replace(",", ""))
    except InvalidOperation:
        return None
    if unit:
        amount *= SCALE.get(unit[0].lower(), 1000)
    return amount.normalize()


def money_in(content: str) -> set[Decimal]:
    content = content.translate(DEVANAGARI_DIGITS)
    found = {_amount(m[1] or m[3], m[2] or m[4]) for m in MONEY.finditer(content)}
    found |= {_amount(m[1], m[2]) for m in RANGE.finditer(content)}
    return found - {None}


def numbers_in(content: str) -> set[Decimal]:
    return {_amount(m[1]) for m in BARE.finditer(content.translate(DEVANAGARI_DIGITS))} - {None}


def times_in(content: str) -> set[tuple[int, int]]:
    found = set()
    for m in CLOCK.finditer(content.translate(DEVANAGARI_DIGITS)):
        hour, minute = int(m[1] or m[4] or m[6]), int(m[2] or m[5] or 0)
        found.add((hour % 12, minute))  # "10 baje" and "10:00 AM" are the same fact
    return found


def problems(reply: str, *, facts: str, approved_prices: set[Decimal], free_allowed: bool) -> list[str]:
    """Reasons a reply may not be sent. Empty means it is supported by the facts."""
    issues = []
    prices = {p.normalize() for p in approved_prices}
    if unapproved := money_in(reply) - prices:
        issues.append(f"unapproved price {sorted(map(str, unapproved))}")
    if unknown := {n for n in numbers_in(reply) if n >= 50} - numbers_in(facts) - prices - money_in(facts):
        issues.append(f"unsupported number {sorted(map(str, unknown))}")
    if invented := times_in(reply) - times_in(facts):
        issues.append(f"unsupported time {sorted(invented)}")
    if FALSE_ACTION.search(reply):
        issues.append("claims a booking action")
    if FALSE_SLOT.search(reply):
        issues.append("claims availability")
    if FREE.search(reply) and not free_allowed:
        issues.append("claims something is free")
    return issues
