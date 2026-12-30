"""LangGraph workflow for one customer message.

intent -> route -> booking | retrieval -> conversation | consent | dismiss
       -> lead -> (handoff) -> end
"""
from typing import TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

from app.agents import booking, conversation, handoff, intent, lead, retrieval
from app.agents.context import Turn, turn_of
from app.agents.intent import is_no, is_yes, safety_reason
from app.services import consent

ONE_SHOT = {"opt_in", "handoff_offer", "lead_name"}
INFORMATION = {"services", "pricing", "hours", "location", "question", "greeting", "thanks"}


class State(TypedDict, total=False):
    route: str


def decide(turn: Turn) -> str:
    draft, found = turn.draft, turn.understanding
    awaiting = draft.get("awaiting")
    if awaiting in ONE_SHOT:
        draft.pop("awaiting")
    prefix, _, value = turn.choice.partition(":")
    if prefix == "human":
        if value == "yes":
            turn.handoff_reason = "customer_request"
            return "handoff"
        return "dismiss"
    if prefix == "optin":
        return "consent"
    if turn.choice:
        return "booking"
    if reason := safety_reason(turn):
        turn.handoff_reason = reason
        return "handoff"
    if awaiting == "opt_in" and found["intent"] not in booking.INTENTS and (is_yes(turn.text) or is_no(turn.text)):
        return "consent"
    if awaiting == "handoff_offer" and is_yes(turn.text):
        turn.handoff_reason = "customer_request"
        return "handoff"
    if awaiting == "handoff_offer" and is_no(turn.text) and found["intent"] in ("other", "cancel"):
        return "dismiss"
    if awaiting == "lead_name" and found["intent"] == "other" and (name := lead.plausible_name(turn.text)):
        turn.customer.name = name
        return "named"
    if found["intent"] in booking.INTENTS or (awaiting == "confirm" and (is_yes(turn.text) or is_no(turn.text))):
        return "booking"
    if draft.get("flow"):
        answers_booking = (found.get("date") or found.get("time")) and found["intent"] != "hours"
        picks_service = awaiting == "service" and found.get("service") and "?" not in turn.text
        gives_name = awaiting == "name" and lead.plausible_name(turn.text) and found["intent"] == "other"
        if found["intent"] not in INFORMATION or answers_booking or picks_service or gives_name:
            return "booking"
    return "answer"


async def intent_node(state: State, config: RunnableConfig) -> State:
    turn = turn_of(config)
    await intent.run(turn)
    return {"route": decide(turn)}


async def consent_node(state: State, config: RunnableConfig) -> State:
    turn = turn_of(config)
    if turn.choice == "optin:yes" or (not turn.choice and is_yes(turn.text)):
        consent.opt_in(turn.customer, "whatsapp_booking_question")
        turn.say("reminder_yes")
    else:
        turn.say("reminder_no")
    return {}


async def dismiss_node(state: State, config: RunnableConfig) -> State:
    turn_of(config).say("okay")
    return {}


async def named_node(state: State, config: RunnableConfig) -> State:
    turn = turn_of(config)
    turn.say("noted", name=turn.customer.name)
    return {}


def _node(function):
    async def node(state: State, config: RunnableConfig) -> State:
        await function(turn_of(config))
        return {}
    return node


def build():
    graph = StateGraph(State)
    graph.add_node("intent", intent_node)
    graph.add_node("retrieval", _node(retrieval.run))
    graph.add_node("conversation", _node(conversation.run))
    graph.add_node("booking", _node(booking.run))
    graph.add_node("consent", consent_node)
    graph.add_node("dismiss", dismiss_node)
    graph.add_node("named", named_node)
    graph.add_node("lead", _node(lead.run))
    graph.add_node("handoff", _node(handoff.run))
    graph.add_edge(START, "intent")
    graph.add_conditional_edges("intent", lambda state: state["route"], {
        "booking": "booking", "answer": "retrieval", "consent": "consent", "dismiss": "dismiss", "named": "named",
        "handoff": "lead"})
    graph.add_edge("retrieval", "conversation")
    for name in ("conversation", "booking", "consent", "dismiss", "named"):
        graph.add_edge(name, "lead")
    graph.add_conditional_edges("lead", _after_lead, {"handoff": "handoff", END: END})
    graph.add_edge("handoff", END)
    return graph.compile()


def _after_lead(state: State, config: RunnableConfig) -> str:
    return "handoff" if turn_of(config).handoff_reason else END


workflow = build()


async def run_turn(turn: Turn) -> None:
    await workflow.ainvoke({}, config={"configurable": {"turn": turn}})
