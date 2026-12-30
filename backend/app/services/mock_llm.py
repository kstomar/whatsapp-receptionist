"""Offline stand-in for a language model, so the whole workflow runs without API keys.

It matches keywords and quotes stored answers. It exercises every code path but does not
represent the language quality of a real model.
"""
import re
from difflib import get_close_matches

from app.services import dates, safety

PATTERNS = [
    ("reschedule", r"reschedul|postpone|prepone|(?:change|shift|move|badal|badlo).{0,25}(?:appointment|booking|time|date)|(?:appointment|booking).{0,25}(?:change|shift|move|badal)|(?:अपॉइंटमेंट|बुकिंग|समय).{0,20}बदल"),
    ("cancel", r"\bcancel|रद्द|कैंसिल"),
    ("my_appointments", r"my (?:appointments?|bookings?)|(?:mera|meri) (?:appointment|booking).{0,12}(?:kab|status|hai)|when is my|मेरा अपॉइंटमेंट (?:कब|है)"),
    ("check_availability", r"(?:slot|time|appointment|today|tomorrow|kal|aaj)\b.{0,30}availab|availab\w*.{0,30}(?:slot|time|appointment|today|tomorrow|kal|aaj)|(?:free|open) slot|slots?\b|khali|(?:when|kab) (?:can i|aa sak)|उपलब्ध|खाली"),
    ("book", r"\bbook|appointment|schedule|reserve|(?:milna|dikhana|aana) (?:hai|chaht)|बुक|अपॉइंटमेंट|मिलना"),
    ("complaint", r"complain|terrible|worst|refund|unhappy|not happy|disappointed|bekar|bekaar|ghatiya|शिकायत|खराब"),
    ("pricing", r"price|cost|charge|fee\b|fees|rate|how much|kitn[ae]|kimat|keemat|paise|कीमत|कितन|दाम|फीस|शुल्क"),
    ("hours", r"timings?|opening|\bopen\b|closed?\b|hours|holiday|khul|kab tak|kitne baje|chutti|समय|खुल|छुट्टी"),
    ("location", r"address|location|where are you|where is|directions?|map\b|\bkaha[n]?\b|pata\b|पता|कहाँ|कहां"),
    ("services", r"services?\b|what do you (?:do|offer)|offer|kya kya|सेवा|सर्विस"),
    ("thanks", r"^(?:thanks?|thank you|thx|shukriya|dhanyavaa?d|धन्यवाद|शुक्रिया)"),
    ("greeting", r"^(?:hi+|hello+|hey|namaste|namaskar|good (?:morning|afternoon|evening)|नमस्ते|नमस्कार|हेलो|हैलो)[\s!.,]*(?:ji|there|sir|madam)?[\s!.]*$"),
]


def run(task) -> dict:
    return {"understand": _understand, "reply": _reply, "summary": _summary, "image": _image}[task.purpose](task.context)


def _understand(context: dict) -> dict:
    message, lowered = context["text"], context["text"].lower().strip()
    intent = next((name for name, pattern in PATTERNS if re.search(pattern, lowered)), None)
    if intent is None:
        intent = "question" if "?" in message or re.search(r"^(?:do|does|is|are|can|what|which|how|kya|क्या)\b", lowered) or "क्या" in lowered else "other"
    if safety.MEDICAL_ADVICE.search(message) and intent not in ("book", "cancel", "reschedule"):
        intent = "medical_advice"
    if safety.WANTS_HUMAN.search(message):
        intent = "human"
    day, hour = dates.parse_date(message, context["today"]), dates.parse_time(message)
    if intent in ("hours", "location") and hour:
        hour = None
    name = re.search(r"(?:my name is|i am|i'm|mera naam|मेरा नाम)\s+([^\W\d_]+(?:\s+(?!hai\b|and\b|है)[^\W\d_]+)?)", message, re.I)
    email = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+\w", message)
    need = re.search(r"(?:i need|i want|looking for|mujhe|मुझे)\s+(.{4,120})", message, re.I)
    return {"intent": intent, "service": _service(lowered, context["services"]), "date": day.isoformat() if day else None,
            "time": hour.strftime("%H:%M") if hour else None, "day_part": dates.parse_day_part(message),
            "name": name[1].title() if name else None, "email": email[0] if email else None,
            "requirement": need[0] if need else None, "budget": None, "emergency": bool(safety.EMERGENCY.search(message))}


def _service(lowered: str, services: list) -> str | None:
    names = {label.lower(): s.name for s in services for label in (s.name, *s.aliases)}
    found = [label for label in names if re.search(rf"(?<!\w){re.escape(label)}(?!\w)", lowered)]
    if found:
        return names[max(found, key=len)]
    words = {w: name for label, name in names.items() for w in label.split() if len(w) >= 5}
    for word in re.findall(r"\w{5,}", lowered):
        if close := get_close_matches(word, words, 1, 0.84):
            return words[close[0]]
    return None


STOPWORDS = set("the and for are you your have has with what when where which how can does will about any there this that is do i a in of to me my we on hai kya aap mujhe ka ki ke".split())


def _reply(context: dict) -> dict:
    if context["direct"]:
        return {"answered": True, "reply": context["direct"], "passages_used": []}
    asked = {w[:5] for w in re.findall(r"\w{3,}", context["text"].lower()) if w not in STOPWORDS}
    best, best_score = None, 0
    for passage in context["passages"]:
        parts = [passage.content] if passage.kind == "faq" else re.split(r"(?<=[.!?।])\s+|\n", passage.content)
        for part in parts:
            score = len(asked & {w[:5] for w in re.findall(r"\w{3,}", part.lower())})
            if score > best_score:
                best, best_score = (passage, part), score
    if best is None:  # a question in another language shares no words with the answer
        close = next((p for p in context["passages"] if p.kind == "faq" and p.similarity >= 0.5), None)
        best, best_score = (close, close.content) if close else None, 0
    if best is None or (best_score < min(2, len(asked)) and best[0].similarity < 0.5):
        return {"answered": False, "reply": "", "passages_used": []}
    passage, part = best
    return {"answered": True, "reply": part.split("\nA: ", 1)[-1].strip()[:900], "passages_used": [passage.chunk_id]}


def _summary(context: dict) -> dict:
    last = next((m.body for m in reversed(context["messages"]) if m.direction == "in" and m.body), "")
    return {"summary": f"{context['known']}\nLast customer message: {last[:300]}".strip()}


def _image(context: dict) -> dict:
    return {"description": f"Image received ({context.get('mime', 'unknown type')}). Offline mode does not read images."}
