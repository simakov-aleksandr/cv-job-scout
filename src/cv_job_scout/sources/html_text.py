"""Plain text out of the HTML that vacancy descriptions come in."""

import re
from collections.abc import Iterable
from html.parser import HTMLParser

BLOCK_TAGS = {
    "p",
    "div",
    "br",
    "ul",
    "ol",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "tr",
    "section",
    "dl",
    "dt",
    "dd",
}
# Their content is no text a reader sees.
HIDDEN_TAGS = {"head", "script", "style", "noscript", "template"}


class _TextCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        # How deep inside hidden tags the parser is.
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.hidden += tag in HIDDEN_TAGS
        if tag == "li":
            self.parts.append("\n- ")
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in HIDDEN_TAGS:
            self.hidden = max(self.hidden - 1, 0)
        if tag in BLOCK_TAGS or tag == "li":
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    """The text a reader sees, one block per line, list items marked with a dash."""
    collector = _TextCollector()
    collector.feed(html)
    collector.close()
    lines = (
        re.sub(r"[ \t\xa0]+", " ", line).strip()
        for line in "".join(collector.parts).splitlines()
    )
    return "\n".join(line for line in lines if line and line != "-")


def join_sections(sections: Iterable[str]) -> str:
    """The sections in order, a blank line between them, without the empty ones."""
    return "\n\n".join(
        stripped for section in sections if (stripped := section.strip())
    )
