"""Bounded extraction from untrusted files. Run the parser in a short-lived process."""

import io
import json
import logging
import resource
import sys
import unicodedata
import zipfile
from pathlib import PurePath

from defusedxml.ElementTree import fromstring
from pypdf import PdfReader

MAX_BYTES = 10 * 1024 * 1024
MAX_TEXT = 250_000
MAX_LOCATIONS = 2000
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
CONTENT_TYPES = "{http://schemas.openxmlformats.org/package/2006/content-types}"
WORD_CONTENT = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"


def docx_parts(blob: bytes):
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        files = archive.infolist()
        names = {item.filename for item in files}
        if (
            len(files) > 1000
            or len(files) != len(names)
            or sum(item.file_size for item in files) > 30 * 1024 * 1024
            or any(
                item.flag_bits & 1
                or item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or "vbaproject" in item.filename.casefold()
                for item in files
            )
        ):
            raise ValueError("unsupported DOCX archive")
        parts = []
        for name in ("[Content_Types].xml", "word/document.xml"):
            with archive.open(name) as stream:
                data = stream.read(4 * 1024 * 1024 + 1)
                if len(data) > 4 * 1024 * 1024:
                    raise ValueError("DOCX XML too large")
                parts.append(fromstring(data, forbid_dtd=True))
        types, document = parts
        is_word = any(
            node.get("PartName") == "/word/document.xml" and node.get("ContentType") == WORD_CONTENT
            for node in types.findall(CONTENT_TYPES + "Override")
        )
        if not is_word or document.tag != WORD + "document":
            raise ValueError("invalid DOCX structure")
        return document


def text_content(blob: bytes):
    value = blob.decode("utf-8-sig")
    if any(unicodedata.category(c) == "Cc" and c not in "\t\r\n" for c in value):
        raise ValueError("binary data")
    return value


def validate(filename: str, blob: bytes):
    name = unicodedata.normalize("NFC", filename).strip()
    if (
        not name
        or len(name) > 180
        or name.startswith(".")
        or PurePath(name).name != name
        or "\\" in name
        or ":" in name
        or any(unicodedata.category(char).startswith("C") for char in name)
    ):
        raise ValueError("invalid filename")
    kind = PurePath(name).suffix[1:].lower()
    if kind == "markdown":
        kind = "md"
    if kind in {"md", "txt"}:
        if blob.startswith((b"%PDF-", b"PK\x03\x04")):
            raise ValueError("extension does not match content")
        text_content(blob)
    elif kind == "pdf":
        if not blob.startswith(b"%PDF-") or not blob.rstrip().endswith(b"%%EOF"):
            raise ValueError("invalid PDF signature")
    elif kind == "docx":
        docx_parts(blob)
    else:
        raise ValueError("unsupported extension")
    return name, kind


def locations(kind, blob):
    if kind == "pdf":
        pdf = PdfReader(io.BytesIO(blob), strict=True)
        if pdf.is_encrypted or len(pdf.pages) > 300:
            raise ValueError("unsupported PDF")
        for number, page in enumerate(pdf.pages, 1):
            stream = page.get_contents()
            if stream is not None and len(stream.get_data()) > 4 * 1024 * 1024:
                raise ValueError("PDF page content too large")
            yield ("page", number, page.extract_text() or "")
    elif kind == "docx":
        for number, paragraph in enumerate(docx_parts(blob).iter(WORD + "p"), 1):
            yield (
                "paragraph",
                number,
                "".join(node.text or "" for node in paragraph.iter(WORD + "t")),
            )
    else:
        text = text_content(blob)
        for number, line in enumerate(io.StringIO(text, newline=None), 1):
            yield ("line", number, line)


def extract(kind, blob):
    remaining = MAX_TEXT
    records = []
    for source_kind, number, raw in locations(kind, blob):
        if number > MAX_LOCATIONS or remaining <= 0:
            break
        content = raw.replace("\x00", "").strip()[:remaining]
        if content:
            records.append((source_kind, number, content))
            remaining -= len(content)
    return records


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    resource.setrlimit(resource.RLIMIT_CPU, (12, 12))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
    try:
        sys.stdout.write(json.dumps(extract(sys.argv[1], sys.stdin.buffer.read(MAX_BYTES))))
    except Exception:
        sys.exit(1)
