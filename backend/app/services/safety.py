"""Rules that must hold whatever the language model says."""
import re

OPT_OUT = {"stop", "unsubscribe", "stop messages", "opt out", "optout", "band karo", "message band karo", "बंद करो",
           "बंद करें", "स्टॉप"}
OPT_IN = {"start", "subscribe", "opt in", "optin", "स्टार्ट"}

EMERGENCY = re.compile(
    r"chest pain|heart attack|can'?t breathe|cannot breathe|difficulty breathing|not breathing|unconscious|"
    r"severe bleeding|heavy bleeding|bleeding (?:a lot|badly|heavily)|suicid|kill myself|overdose|seizure|stroke|"
    r"seene (?:me|mein) dard|saans nahi|saans nhi|behosh|bahut khoon|"
    r"सीने में दर्द|सांस नहीं|साँस नहीं|बेहोश|बहुत खून|दिल का दौरा", re.I)

MEDICAL_ADVICE = re.compile(
    r"\bdiagnos\w*|\bdos(?:e|age)\b|\bprescri\w*|side effects?|"
    r"(?:which|what|kaun ?si|konsi|kya|koi)\s+(?:\w+\s+){0,2}(?:medicine|tablet|antibiotic|dawai|dawa|goli)|"
    r"(?:medicine|tablet|antibiotic|dawai|dawa|goli)\s+(?:\w+\s+){0,3}(?:should|can|le lu|lu|loon|khau|khaun|batao|bataiye|suggest)|"
    r"should i (?:take|stop|be worried)|is (?:it|this) (?:serious|cancer|infected|infection|normal)|"
    r"what (?:is|could be) wrong with (?:me|my)|(?:interpret|read|explain|check) my (?:report|x-?ray|test|scan)|"
    r"do i have (?!an? appointment|to\b|any appointment)\w+|"
    r"(?:कौन सी|क्या|कोई)\s+(?:\S+\s+){0,2}(?:दवा|दवाई|गोली)|दवा(?:ई)? (?:बताओ|बताइए|लूं|लूँ)", re.I)

WANTS_HUMAN = re.compile(
    r"\b(?:talk|speak|connect|chat)\b.{0,20}\b(?:human|person|someone|agent|staff|manager|owner|representative)\b|"
    r"\b(?:human|real person|live agent|customer care|representative)\b|"
    r"(?:insaan|manager|owner|staff|kisi) se (?:\w+ )?(?:baat|bat)|(?:इंसान|मैनेजर|स्टाफ|किसी) से (?:\S+ )?बात", re.I)


def normalise(message: str) -> str:
    return re.sub(r"[.!\s]+", " ", message.strip().lower()).strip()


def is_opt_out(message: str) -> bool:
    return normalise(message) in OPT_OUT


def is_opt_in(message: str) -> bool:
    return normalise(message) in OPT_IN


def matches_keyword(message: str, keywords: list[str]) -> str | None:
    lowered = message.lower()
    for keyword in keywords:
        if keyword.strip() and re.search(rf"(?<!\w){re.escape(keyword.strip().lower())}(?!\w)", lowered):
            return keyword.strip()
    return None
