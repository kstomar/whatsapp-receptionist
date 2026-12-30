"""Deterministic English / Hindi / Hinglish detection."""
import re

DEVANAGARI = re.compile(r"[\u0900-\u097F]")
DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

# Romanised Hindi words that are not also ordinary English words.
HINGLISH = set("""
hai hain hoon hu ho tha thi kya kyu kyun kaise kaisa kaisi kab kahan kaha kaun kitna kitne kitni mujhe mujhko mera meri
mere aap aapka aapke aapki aapko tum tumhara hum humko humein chahiye chaiye karna karni karne karo kare karein kardo
karwana karwani karana karni krna krni krdo nahi nahin nhi haan han haa ji bhai bhaiya didi acha accha theek thik sahi
baje kal aaj parso subah dopahar shaam raat abhi baad pehle wala wali wale ke ki ka ko se mein par aur ya lekin
milega milegi milenge batao bataiye bataye batana dijiye dijiyega chahta chahti raha rahi rahe hoga hogi sakta sakte
sakti paisa paise rupaye dard bukhar dawai dawa namaste namaskar shukriya dhanyavaad somvar mangalvar budhvar guruvar
shukravar shanivar ravivar kripya zaroor bilkul matlab yeh woh isko usko koi kuch sab bahut thoda samay
""".split())
AMBIGUOUS = {"se", "par", "ho", "ya", "ki", "ka", "ko", "ke", "ji", "han", "hu", "sab", "dawa", "koi"}


def detect_language(message: str, previous: str = "") -> str:
    """Return en, hi or hinglish. Falls back to the previous language for texts with no signal."""
    if DEVANAGARI.search(message):
        return "hi"
    words = re.findall(r"[a-z]+", message.lower())
    hits = [word for word in words if word in HINGLISH]
    strong = [word for word in hits if word not in AMBIGUOUS]
    if strong or len(hits) >= 2:
        return "hinglish"
    if len(words) < 3 and previous:
        return previous  # "ok", "5 pm", a name
    return "en"


def choose_language(detected: str, supported: list[str], default: str) -> str:
    if detected in supported:
        return detected
    if detected == "hinglish" and "hi" in supported:
        return "hi"
    return default if default in supported or not supported else supported[0]
