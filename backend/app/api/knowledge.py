import mimetypes
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import select

from app.api.deps import CurrentUser, Session, as_dict, find, owner_only
from app.config import get_config
from app.models import KnowledgeSource
from app.queue import ask, enqueue
from app.services import files, web

router = APIRouter(prefix="/knowledge", tags=["knowledge"])
Owner = [Depends(owner_only)]


class UrlIn(BaseModel):
    url: HttpUrl


class TextIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=500_000)


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=1000)


async def _add(session, **values) -> dict:
    source = KnowledgeSource(**values)
    session.add(source)
    await session.commit()
    await enqueue("index_source", source.id)
    return as_dict(source, "content")


@router.get("")
async def sources(user: CurrentUser, session: Session):
    return [as_dict(s, "content", preview=s.content[:200]) for s in await session.scalars(select(KnowledgeSource).order_by(KnowledgeSource.id.desc()))]


@router.post("/files", dependencies=Owner, status_code=201)
async def upload(file: UploadFile, session: Session):
    limit = get_config().max_upload_mb * 1024 * 1024
    data = await file.read(limit + 1)
    name = (file.filename or "document")[:200]
    mime = files.EXTENSIONS.get("." + name.rsplit(".", 1)[-1].lower()) or files.base_mime(file.content_type or mimetypes.guess_type(name)[0] or "")
    if mime not in files.DOCUMENT_TYPES:
        raise HTTPException(422, "Upload a PDF, DOCX, TXT, MD, CSV or HTML file")
    try:
        path = files.save(data, mime, "knowledge")
    except files.FileError as error:
        raise HTTPException(413, str(error)) from None
    return await _add(session, kind="file", title=name, reference=path, mime_type=mime)


@router.post("/urls", dependencies=Owner, status_code=201)
async def add_url(data: UrlIn, session: Session):
    url = str(data.url)
    if await session.scalar(select(KnowledgeSource.id).where(KnowledgeSource.kind == "url", KnowledgeSource.reference == url)):
        raise HTTPException(409, "This page is already added")
    try:
        await web.resolve_public(url)
    except web.UnsafeUrl as error:
        raise HTTPException(422, str(error)) from None
    return await _add(session, kind="url", title=url[:200], reference=url)


@router.post("/texts", dependencies=Owner, status_code=201)
async def add_text(data: TextIn, session: Session):
    return await _add(session, kind="text", title=data.title, reference=uuid4().hex, content=data.content)


@router.post("/{source_id}/reindex", dependencies=Owner, status_code=202)
async def reindex(source_id: int, session: Session):
    source = await find(session, KnowledgeSource, source_id)
    source.status = "pending"
    await session.commit()
    await enqueue("index_source", source_id)
    return as_dict(source, "content")


@router.delete("/{source_id}", dependencies=Owner, status_code=204)
async def remove(source_id: int, session: Session):
    source = await find(session, KnowledgeSource, source_id)
    if source.kind == "faq":
        raise HTTPException(409, "Delete this question under FAQs")
    await session.delete(source)
    await session.commit()
    if source.kind == "file":
        files.remove(source.reference)


@router.post("/search")
async def search(data: SearchIn, user: CurrentUser):
    """Lets the owner see which passages a question finds."""
    try:
        return await ask("search_knowledge", data.query)
    except TimeoutError:
        raise HTTPException(503, "Search is busy or the background worker is not running. Try again.") from None
