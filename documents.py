"""Turn files into plain text, using the standard library (and pdftotext for PDFs)."""

import posixpath
import re
import subprocess
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote
from xml.etree import ElementTree

PATTERNS = ["*.txt", "*.md", "*.pdf", "*.epub", "*.docx", "*.html", "*.htm", "*.xhtml"]


class _TextExtractor(HTMLParser):
    BLOCKS = {"p", "div", "br", "li", "tr", "section", "article", "blockquote", "pre",
              "h1", "h2", "h3", "h4", "h5", "h6"}
    HIDDEN = {"script", "style", "title", "nav", "template"}

    def __init__(self):
        super().__init__()
        self.parts, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.HIDDEN:
            self.hidden += 1
        elif tag in self.BLOCKS:
            self.parts.append("\n\n")

    def handle_startendtag(self, tag, attrs):  # <title/> must not hide the rest
        if tag in self.BLOCKS:
            self.parts.append("\n\n")

    def handle_endtag(self, tag):
        if tag in self.HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        elif tag in self.BLOCKS:
            self.parts.append("\n\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(re.sub(r"\s+", " ", data))


def _decode(data):
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def _html(data):
    parser = _TextExtractor()
    parser.feed(_decode(data))
    parser.close()
    return "".join(parser.parts)


def _pdf(path):
    try:
        result = subprocess.run(["pdftotext", "-nopgbrk", "-enc", "UTF-8", str(path), "-"],
                                capture_output=True)
    except FileNotFoundError:
        raise ValueError("Reading PDFs needs pdftotext (package poppler-utils)") from None
    if result.returncode:
        locked = b"password" in result.stderr.lower()
        raise ValueError("This PDF is password protected" if locked
                         else "This PDF is damaged or not really a PDF")
    # Rejoin words hyphenated across lines.
    return re.sub(r"(\w)-\n(?=[a-z])", r"\1", result.stdout.decode("utf-8", "replace"))


def _epub(path):
    with zipfile.ZipFile(path) as book:
        container = ElementTree.fromstring(book.read("META-INF/container.xml"))
        package_path = container.find(".//{*}rootfile").get("full-path")
        package = ElementTree.fromstring(book.read(package_path))
        files = {i.get("id"): i.get("href") for i in package.findall(".//{*}manifest/{*}item")}
        folder = posixpath.dirname(package_path)
        chapters = [posixpath.normpath(posixpath.join(folder, unquote(files[ref.get("idref")])))
                    for ref in package.findall(".//{*}spine/{*}itemref")
                    if ref.get("idref") in files]
        present = set(book.namelist())
        return "\n\n".join(_html(book.read(c)) for c in chapters if c in present)


def _docx(path):
    with zipfile.ZipFile(path) as document:
        root = ElementTree.fromstring(document.read("word/document.xml"))
    return "\n\n".join("".join(t.text or "" for t in p.iterfind(".//{*}t"))
                       for p in root.iterfind(".//{*}p"))


def read_document(path):
    """Return the text of `path`. Raises ValueError with a readable message."""
    path = Path(path)
    kind = path.suffix.lower()
    try:
        if kind == ".pdf":
            text = _pdf(path)
        elif kind == ".epub":
            text = _epub(path)
        elif kind == ".docx":
            text = _docx(path)
        elif kind in (".html", ".htm", ".xhtml"):
            text = _html(path.read_bytes())
        else:
            data = path.read_bytes()
            if b"\0" in data[:4096]:
                raise ValueError("This does not look like a text document")
            text = _decode(data)
    except OSError as error:
        raise ValueError(error.strerror or str(error)) from error
    except (zipfile.BadZipFile, KeyError, AttributeError, ElementTree.ParseError) as error:
        raise ValueError("The file is damaged or not supported") from error
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\0", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n[ \t]*(?:\n[ \t]*)+", "\n\n", text).strip()
    if not text:
        raise ValueError("No text found. Scanned pages are pictures and cannot be read")
    return text
