"""A Telegram channel's web preview, t.me/s/<channel>: its latest posts, without login.

A post is an element with the class `tgme_widget_message` and `data-post="<channel>/<number>"`.
"""

from html.parser import HTMLParser

import httpx

from cv_job_scout.models import Post, PostLink
from cv_job_scout.sources.config import TelegramChannel
from cv_job_scout.sources.vacancy_links import VacancyLink, vacancy_link

PREVIEW_URL = "https://t.me/s/{channel}"
# Elements without an end tag.
VOID_TAGS = frozenset(
    ["area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "wbr"]
)


def fetch(http: httpx.Client, channel: TelegramChannel) -> list[Post]:
    """The posts in the preview that have a text, oldest first."""
    response = http.get(PREVIEW_URL.format(channel=channel.channel))
    if response.is_redirect:
        # To the channel's card: it is private, does not exist or has the preview turned off.
        raise ValueError("the channel has no public preview")
    response.raise_for_status()
    parser = _PreviewParser(channel.name)
    parser.feed(response.text)
    parser.close()
    if not parser.found_any:
        raise ValueError("no posts in the channel's preview")
    return parser.posts()


class _PostParts:
    def __init__(self, path: str) -> None:
        # <channel>/<number>
        self.path = path
        self.published_at: str | None = None
        self.text: list[str] = []
        self.links: dict[str, VacancyLink] = {}

    def add_link(self, link: VacancyLink) -> int:
        """Returns the link's number in the post. A repeated link keeps its number and the first role it names."""
        first = self.links.get(link.page_key)
        if first is None or first.title is None:
            self.links[link.page_key] = link
        return list(self.links).index(link.page_key) + 1


class _PreviewParser(HTMLParser):
    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=True)
        self._source = source
        self._posts: list[_PostParts] = []
        # How many elements are open inside the post's text, itself included.
        self._text_depth = 0
        # The URL of the link being read and its text so far.
        self._link: tuple[str, list[str]] | None = None
        self._in_date = False

    @property
    def found_any(self) -> bool:
        return bool(self._posts)

    def posts(self) -> list[Post]:
        return [
            Post.model_validate(
                {
                    "key": f"{self._source}:{parts.path.rpartition('/')[2]}",
                    "source": self._source,
                    "url": f"https://t.me/{parts.path}",
                    "published_at": parts.published_at,
                    "text": text,
                    "links": [
                        PostLink(url=link.url, title=link.title)
                        for link in parts.links.values()
                    ],
                }
            )
            for parts in self._posts
            if (text := "".join(parts.text).strip())
        ]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {name: value or "" for name, value in attrs}
        classes = values.get("class", "").split()
        if "tgme_widget_message" in classes and values.get("data-post"):
            self._posts.append(_PostParts(values["data-post"]))
            self._text_depth, self._link, self._in_date = 0, None, False
        elif not self._posts:
            return
        elif self._text_depth:
            if tag == "br":
                self._posts[-1].text.append("\n")
            elif tag == "a" and values.get("href"):
                self._link = (values["href"], [])
            self._text_depth += tag not in VOID_TAGS
        # A reply quotes the post it answers in a text element of its own.
        elif (
            "tgme_widget_message_text" in classes
            and "js-message_reply_text" not in classes
        ):
            self._text_depth = 1
        elif "tgme_widget_message_date" in classes:
            self._in_date = True
        elif tag == "time" and self._in_date:
            self._posts[-1].published_at = values.get("datetime") or None

    def handle_endtag(self, tag: str) -> None:
        if not self._text_depth:
            self._in_date = self._in_date and tag != "a"
            return
        if tag in VOID_TAGS:
            return
        if tag == "a" and self._link:
            url, text = self._link
            self._link = None
            if link := vacancy_link(url, "".join(text)):
                number = self._posts[-1].add_link(link)
                self._posts[-1].text.append(f" [link {number}]")
        self._text_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._text_depth:
            self._posts[-1].text.append(data)
            if self._link:
                self._link[1].append(data)
