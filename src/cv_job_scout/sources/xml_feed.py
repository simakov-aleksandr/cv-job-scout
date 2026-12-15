"""Reading the boards that answer with XML."""

from xml.etree import ElementTree


def parse_feed(content: bytes, root_tag: str) -> ElementTree.Element:
    """The feed's root. Another root is a ValueError: a page in place of the feed must not pass for an empty board."""
    # ElementTree resolves no external entities, and expat limits how far internal ones expand.
    root = ElementTree.fromstring(content)  # noqa: S314
    if root.tag != root_tag:
        raise ValueError(f"expected <{root_tag}>, got <{root.tag}>")
    return root


def child_text(element: ElementTree.Element, tag: str) -> str:
    """The text of the child, empty if there is no such child."""
    return (element.findtext(tag) or "").strip()


def required_text(element: ElementTree.Element, tag: str) -> str:
    if not (text := child_text(element, tag)):
        raise ValueError(f"<{element.tag}> without <{tag}>")
    return text
