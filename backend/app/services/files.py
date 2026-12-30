"""Private file storage and text extraction."""
import io
import re
from pathlib import Path
from uuid import uuid4

from app.config import get_config

DOCUMENT_TYPES = {
    "application/pdf": ".pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "text/plain": ".txt", "text/markdown": ".md", "text/csv": ".csv", "text/html": ".html",
}
IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
AUDIO_TYPES = {"audio/ogg": ".ogg", "audio/mpeg": ".mp3", "audio/mp4": ".m4a", "audio/aac": ".aac", "audio/amr": ".amr",
               "audio/wav": ".wav", "audio/webm": ".webm"}
EXTENSIONS = {ext: mime for mime, ext in {**DOCUMENT_TYPES, **IMAGE_TYPES, **AUDIO_TYPES}.items()}


class FileError(Exception):
    pass


def base_mime(mime: str) -> str:
    return mime.split(";")[0].strip().lower()


def save(data: bytes, mime: str, folder: str) -> str:
    """Store under a random name; the customer's file name is never used as a path."""
    if len(data) > get_config().max_upload_mb * 1024 * 1024:
        raise FileError(f"File is larger than {get_config().max_upload_mb} MB")
    extension = {**DOCUMENT_TYPES, **IMAGE_TYPES, **AUDIO_TYPES}.get(base_mime(mime), ".bin")
    relative = f"{folder}/{uuid4().hex}{extension}"
    target = resolve(relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    return relative


def resolve(relative: str) -> Path:
    root = get_config().storage_dir.resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise FileError("Invalid path")
    return path


def remove(relative: str | None) -> None:
    if relative:
        resolve(relative).unlink(missing_ok=True)


def extract_text(data: bytes, mime: str) -> str:
    mime = base_mime(mime)
    try:
        if mime == "application/pdf":
            from pypdf import PdfReader
            content = "\n\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages[:500])
        elif mime.endswith("wordprocessingml.document"):
            from docx import Document
            document = Document(io.BytesIO(data))
            content = "\n".join(p.text for p in document.paragraphs)
            content += "\n" + "\n".join(" | ".join(c.text for c in row.cells) for t in document.tables for row in t.rows)
        elif mime == "text/html":
            content = html_to_text(data)[1]
        elif mime.startswith("text/"):
            content = data.decode("utf-8", errors="replace")
        else:
            raise FileError(f"Unsupported file type: {mime}")
    except FileError:
        raise
    except Exception as error:  # parsers raise many types on malformed files
        raise FileError(f"Could not read the file: {type(error).__name__}") from error
    return re.sub(r"\n{3,}", "\n\n", content.replace("\x00", "")).strip()


def html_to_text(data: bytes | str) -> tuple[str, str]:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(data, "html.parser")
    title = soup.title.get_text(strip=True) if soup.title else ""
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "svg", "form", "iframe"]):
        tag.decompose()
    lines = (line.strip() for line in soup.get_text("\n").splitlines())
    return title, "\n".join(line for line in lines if line)
