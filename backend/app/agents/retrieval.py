"""Knowledge Retrieval Agent."""
from app.agents.context import Turn
from app.services import knowledge


async def run(turn: Turn) -> None:
    if turn.understanding["intent"] in ("greeting", "thanks"):
        return
    turn.passages = await knowledge.search(turn.session, turn.text)
    if len(turn.text.split()) <= 4:  # "and on Sunday?" only makes sense with the previous question
        previous = [m["text"] for m in turn.history if m["role"] == "customer"][-1:]
        if previous:
            found = {p.chunk_id for p in turn.passages}
            combined = await knowledge.search(turn.session, f"{previous[0]} {turn.text}")
            turn.passages = [*turn.passages, *(p for p in combined if p.chunk_id not in found)][:6]
