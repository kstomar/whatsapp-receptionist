"""Document processing and hybrid (vector + keyword) retrieval."""
import logging
import re
from dataclasses import dataclass

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal
from app.models import Faq, KnowledgeChunk, KnowledgeSource
from app.services import files, web
from app.services.embeddings import embed, similarity_floor

log = logging.getLogger(__name__)
CHUNK_SIZE, CHUNK_OVERLAP = 900, 150


@dataclass
class Passage:
    chunk_id: int
    source_id: int
    title: str
    kind: str
    content: str
    score: float
    similarity: float


def split(content: str) -> list[str]:
    """Pack whole paragraphs, then sentences, into chunks of about CHUNK_SIZE characters."""
    pieces: list[str] = []
    for paragraph in re.split(r"\n\s*\n", content):
        paragraph = paragraph.strip()
        if len(paragraph) <= CHUNK_SIZE:
            pieces.append(paragraph)
            continue
        for sentence in re.split(r"(?<=[.!?।])\s+|\n", paragraph):
            pieces += [sentence[i:i + CHUNK_SIZE] for i in range(0, len(sentence), CHUNK_SIZE)]
    chunks: list[str] = []
    current = ""
    for piece in filter(None, pieces):
        if current and len(current) + len(piece) + 1 > CHUNK_SIZE:
            chunks.append(current)
            tail = current[-CHUNK_OVERLAP:]
            current = tail[tail.find(" ") + 1:] if " " in tail else ""
        current = f"{current}\n{piece}".strip()
    return chunks + [current] if current else chunks


async def index_source(source_id: int) -> None:
    async with SessionLocal() as session:
        source = await session.get(KnowledgeSource, source_id)
        if source is None:
            return
        source.status, source.error = "processing", ""
        await session.commit()
        try:
            title, content, original = source.title, source.content, source.content
            if source.kind == "file":
                content = files.extract_text(files.resolve(source.reference).read_bytes(), source.mime_type)
            elif source.kind == "url":
                response, body = await web.request("GET", source.reference)
                if response.is_error:
                    raise files.FileError(f"The page returned HTTP {response.status_code}")
                mime = files.base_mime(response.headers.get("content-type", "text/html"))
                content = files.extract_text(body, mime)
                if mime == "text/html":
                    title = files.html_to_text(body)[0] or title
            chunks = split(content)
            if not chunks:
                raise files.FileError("No readable text found (scanned PDFs need OCR first)")
            vectors = await embed([f"{title}\n{chunk}" for chunk in chunks])
            # One job at a time replaces the passages. If the owner edited the text meanwhile, that edit queued its own job.
            await session.refresh(source, with_for_update=True)
            if source.content != original:
                await session.rollback()
                return
            await session.execute(delete(KnowledgeChunk).where(KnowledgeChunk.source_id == source.id))
            session.add_all(KnowledgeChunk(source_id=source.id, position=i, content=chunk, embedding=vector)
                            for i, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True)))
            source.title, source.content = title, content
            source.status, source.chunk_count = "ready", len(chunks)
            await session.commit()
        except Exception as error:
            await session.rollback()
            log.warning("Indexing source %s failed: %s", source_id, error)
            source = await session.get(KnowledgeSource, source_id)
            if source:
                source.status, source.error = "failed", str(error)[:500] or type(error).__name__
                await session.commit()


async def sync_faq(session: AsyncSession, faq: Faq, *, removed: bool = False) -> int | None:
    """Mirror an FAQ into the knowledge base. Returns the source to index."""
    reference = f"faq:{faq.id}"
    source = await session.scalar(select(KnowledgeSource).where(KnowledgeSource.kind == "faq",
                                                                KnowledgeSource.reference == reference))
    if removed or not faq.is_active:
        if source:
            await session.delete(source)
        return None
    if source is None:
        source = KnowledgeSource(kind="faq", reference=reference, title=faq.question)
        session.add(source)
    source.title, source.status = faq.question[:200], "pending"
    source.content = f"Q: {faq.question}\nA: {faq.answer}"
    await session.flush()
    return source.id


async def search(session: AsyncSession, query: str, limit: int = 5) -> list[Passage]:
    """Reciprocal rank fusion of cosine similarity and full-text matches."""
    query = query.strip()[:1000]
    if not query:
        return []
    vector = (await embed([query]))[0]
    distance = KnowledgeChunk.embedding.cosine_distance(vector)
    by_vector = (await session.execute(select(KnowledgeChunk.id, distance).order_by(distance).limit(20))).all()
    similarity = {row[0]: 1 - row[1] for row in by_vector}

    words = list(dict.fromkeys(re.findall(r"\w+", query.lower())))[:30]
    keyword_ids: list[int] = []
    if words:
        clauses = " || ".join(f"plainto_tsquery('english', :w{i})" for i in range(len(words)))
        rows = await session.execute(
            text(f"SELECT id FROM knowledge_chunks, (SELECT {clauses} AS q) t WHERE search @@ q "
                 "ORDER BY ts_rank_cd(search, q, 1) DESC, id LIMIT 20"), {f"w{i}": w for i, w in enumerate(words)})
        keyword_ids = [row[0] for row in rows]

    scores: dict[int, float] = {}
    for ranking in ([row[0] for row in by_vector], keyword_ids):
        for rank, chunk_id in enumerate(ranking):
            scores[chunk_id] = scores.get(chunk_id, 0) + 1 / (60 + rank)
    relevant = {i: s for i, s in scores.items() if similarity.get(i, 0) >= similarity_floor() or i in keyword_ids}
    best = sorted(relevant, key=relevant.__getitem__, reverse=True)[:limit]
    chunks = {c.id: c for c in await session.scalars(select(KnowledgeChunk).where(KnowledgeChunk.id.in_(best)))}
    return [Passage(i, chunks[i].source_id, chunks[i].source.title, chunks[i].source.kind, chunks[i].content,
                    round(relevant[i], 4), round(float(similarity.get(i, 0)), 3)) for i in best if i in chunks]


async def ready_count(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(KnowledgeSource).where(KnowledgeSource.status == "ready"))
