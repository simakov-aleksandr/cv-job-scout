"""Plain text out of the HTML that vacancy descriptions come in."""

import re
from collections.abc import Iterable, Mapping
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
    """Collects the text of the whole document, or of the first element with the class `within`."""

    def __init__(self, within: str | None = None) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        # How deep inside hidden tags the parser is.
        self.hidden = 0
        self.within = within
        self.inside = within is None
        # The tag of the element being read, and how many elements with that tag are open in it, itself included.
        # Other tags are not counted: pages leave <p> and <li> unclosed.
        self.element_tag: str | None = None
        self.open_elements = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.hidden += tag in HIDDEN_TAGS
        if self.within and self.element_tag is None:
            if self.within in (dict(attrs).get("class") or "").split():
                self.inside, self.element_tag, self.open_elements = True, tag, 1
            return
        if not self.inside:
            return
        self.open_elements += tag == self.element_tag
        if tag == "li":
            self.parts.append("\n- ")
        elif tag in BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in HIDDEN_TAGS:
            self.hidden = max(self.hidden - 1, 0)
        if not self.inside:
            return
        if tag in BLOCK_TAGS or tag == "li":
            self.parts.append("\n")
        if tag == self.element_tag:
            self.open_elements -= 1
            self.inside = self.open_elements > 0

    def handle_data(self, data: str) -> None:
        if self.inside and not self.hidden:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    """The text a reader sees, one block per line, list items marked with a dash."""
    return _collect_text(html, _TextCollector())


def text_of_class(html: str, name: str) -> str:
    """The text of the page's first element with the class, empty if there is none."""
    return _collect_text(html, _TextCollector(within=name))


def _collect_text(html: str, collector: _TextCollector) -> str:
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


def facts_and_description(facts: Mapping[str, str | None], html: str | None) -> str:
    """The stated facts that have no field in a vacancy, one per line, then the description as plain text."""
    return join_sections(
        [
            "\n".join(f"{name}: {value}" for name, value in facts.items() if value),
            html_to_text(html or ""),
        ]
    )
