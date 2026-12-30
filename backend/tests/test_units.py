from datetime import date, time
from decimal import Decimal

import pytest

from app.agents import guard
from app.agents.intent import is_no, is_yes
from app.agents.lead import plausible_name
from app.services import safety
from app.services.dates import parse_date, parse_time
from app.services.knowledge import split
from app.services.language import choose_language, detect_language

TODAY = date(2026, 12, 29)  # a Tuesday


@pytest.fixture(scope="session", autouse=True)
def database():
    """These tests need no database."""


@pytest.fixture(autouse=True)
def clean():
    pass


@pytest.mark.parametrize("message,expected", [
    ("What are your prices?", "en"), ("I want to book a haircut for tomorrow", "en"), ("मुझे अपॉइंटमेंट चाहिए", "hi"),
    ("haircut ka price kitna hai", "hinglish"), ("kal 5 baje appointment chahiye", "hinglish"), ("aap kab open hote ho", "hinglish"),
    ("Can you come to the clinic", "en"), ("mujhe facial karwana hai", "hinglish")])
def test_language(message, expected):
    assert detect_language(message) == expected


def test_language_falls_back():
    assert detect_language("ok", "hinglish") == "hinglish"
    assert choose_language("hinglish", ["en", "hi"], "en") == "hi"
    assert choose_language("hi", ["en"], "en") == "en"


@pytest.mark.parametrize("message,expected", [
    ("tomorrow", date(2026, 12, 30)), ("kal aaunga", date(2026, 12, 30)), ("कल", date(2026, 12, 30)), ("parso", date(2026, 12, 31)),
    ("day after tomorrow", date(2026, 12, 31)), ("aaj", TODAY), ("friday", date(2027, 1, 1)), ("tuesday", date(2027, 1, 5)),
    ("शुक्रवार को", date(2027, 1, 1)), ("5 jan", date(2027, 1, 5)), ("january 5th", date(2027, 1, 5)), ("15/01", date(2027, 1, 15)),
    ("2027-01-09", date(2027, 1, 9)), ("५ जनवरी", date(2027, 1, 5)), ("31/02", None), ("hello", None), ("may I know the price", None)])
def test_dates(message, expected):
    assert parse_date(message, TODAY) == expected


@pytest.mark.parametrize("message,expected", [
    ("5 pm", time(17)), ("5:30pm", time(17, 30)), ("11 am", time(11)), ("12 pm", time(12)), ("12 am", time(0)), ("shaam 6 baje", time(18)),
    ("subah 10 baje", time(10)), ("5 baje", time(17)), ("11 बजे", time(11)), ("17:45", time(17, 45)), ("at 4", time(16)),
    ("शाम ५ बजे", time(17)), ("25:00", None), ("15/01", None), ("2 people", None), ("I am free", None)])
def test_times(message, expected):
    assert parse_time(message) == expected


@pytest.mark.parametrize("message", ["yes", "Haan", "ok", "theek hai", "हाँ", "yes please", "kar do", "👍", "ji haan confirm"])
def test_yes(message):
    assert is_yes(message)


@pytest.mark.parametrize("message", ["no", "ok what about 5pm?", "yes but not tomorrow", "nahi", "cancel", "hmm", "what is the price", "don't confirm", "yes change it"])
def test_not_yes(message):
    assert not is_yes(message)


def test_cancel_word_depends_on_what_is_asked():
    assert is_yes("yes cancel it", cancelling=True) and is_no("cancel")


@pytest.mark.parametrize("message,expected", [("rahul sharma", "Rahul Sharma"), ("my name is Priya", "Priya"), ("mera naam Amit hai", "Amit"),
                                              ("what is the price", None), ("9876543210", None), ("yes", None)])
def test_names(message, expected):
    assert plausible_name(message) == expected


FACTS = "Haircut: ₹500\nMon: 10:00 AM – 6:00 PM\nParking for 60 cars\nPhone: +91 9876543210"


def check(reply, prices=(500,), free=False):
    return guard.problems(reply, facts=FACTS, approved_prices={Decimal(p) for p in prices}, free_allowed=free)


@pytest.mark.parametrize("reply", ["A haircut costs ₹500.", "Haircut Rs. 500 hai", "We open at 10 AM and close at 6 PM.", "Hum subah 10 baje khulte hain",
                                   "There is parking for 60 cars", "Would you like me to check times?", "हेयरकट ₹५०० का है", "Call +91 9876543210"])
def test_guard_allows_facts(reply):
    assert check(reply) == []


@pytest.mark.parametrize("reply", [
    "A haircut costs ₹450.", "Only Rs 499!", "It is 450 rupees", "Price is 1500", "₹500 - 700", "It costs 2k rupees", "We are open until 9 PM", "Your appointment is confirmed",
    "Aapka appointment book ho gaya", "We have slots available tomorrow", "The first visit is free of cost", "₹४५० लगेगा", "5 hazaar rupaye lagenge", "I have booked it for you"])
def test_guard_blocks_inventions(reply):
    assert check(reply)


@pytest.mark.parametrize("message", ["which medicine should I take", "kaun si dawai lu", "what dosage of paracetamol", "is this serious?", "कौन सी दवा लूं", "can you diagnose this", "please check my report"])
def test_medical_advice(message):
    assert safety.MEDICAL_ADVICE.search(message)


@pytest.mark.parametrize("message", ["I have a fever, book an appointment", "do I have an appointment tomorrow?", "do you have parking", "dentist ka appointment chahiye", "what are your fees"])
def test_not_medical_advice(message):
    assert not safety.MEDICAL_ADVICE.search(message)


def test_emergency_and_opt_out():
    assert safety.EMERGENCY.search("I have severe chest pain") and safety.EMERGENCY.search("seene mein dard ho raha hai")
    assert safety.is_opt_out(" STOP. ") and safety.is_opt_out("बंद करो") and not safety.is_opt_out("don't stop by today")
    assert safety.matches_keyword("I will call my lawyer", ["lawyer"]) and not safety.matches_keyword("lawyers", ["lawyer"])


def test_split_keeps_everything_in_bounded_chunks():
    content = "\n\n".join(f"Paragraph {i} " + "word " * 60 for i in range(20))
    chunks = split(content)
    assert all(len(c) <= 1100 for c in chunks) and all(any(f"Paragraph {i} " in c for c in chunks) for i in range(20))
    assert split("") == [] and split("short") == ["short"]


def test_offline_model_answers_a_question_in_another_language():
    from types import SimpleNamespace

    from app.services import mock_llm
    faq = SimpleNamespace(chunk_id=1, kind="faq", content="Q: Is parking available?\nA: Yes, in the basement.", similarity=0.72)
    context = {"direct": "", "text": "पार्किंग है क्या?", "passages": [faq]}
    assert mock_llm._reply(context)["reply"] == "Yes, in the basement."
    faq.similarity = 0.3
    assert mock_llm._reply(context)["answered"] is False
