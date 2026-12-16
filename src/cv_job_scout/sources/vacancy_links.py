"""Which links of a post point to a vacancy, told by the URL alone, and what their text says of it."""

import re
from dataclasses import dataclass
from urllib.parse import SplitResult, parse_qs, parse_qsl, urlencode, urlsplit

from cv_job_scout.sources.board_links import PATH_HOSTS, BoardLink, board_link
from cv_job_scout.sources.config import BoardAdapter

UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
# Paths of one vacancy on the boards that are read by link.
VACANCY_PATHS: dict[BoardAdapter, re.Pattern[str]] = {
    "ashby": re.compile(rf"/[^/]+/({UUID})(?:/application)?/?", re.IGNORECASE),
    "greenhouse": re.compile(r"/[^/]+/jobs/(\d+)/?"),
    "lever": re.compile(rf"/[^/]+/({UUID})(?:/apply)?/?", re.IGNORECASE),
    "workable": re.compile(r"/[^/]+/j/([0-9a-z]+)(?:/apply)?/?", re.IGNORECASE),
}
TELEGRAM_HOSTS = frozenset({"t.me", "telegram.me", "telegram.dog"})
# Hosts that careers sites are on.
CAREERS_HOST = re.compile(r"(careers?|jobs)\.")
# A vacancy's page follows one of these parts of a path, a listing ends with it.
LISTING_SEGMENTS = frozenset(
    [
        "jobs",
        "job",
        "vacancy",
        "vacancies",
        "position",
        "positions",
        "posting",
        "postings",
        "opening",
        "openings",
        "career",
        "careers",
        "o",
    ]
)
# Breezy's vacancies. Elsewhere /p/ is usually an article.
BREEZY_VACANCY = re.compile(r"[^/]+\.breezy\.hr/p/[^/]+")
# The vacancy that a company's page shows from its board: /careers?gh_jid=123.
EMBEDDED_VACANCY_PARAMS = frozenset({"gh_jid", "ashby_jid"})
# Parameters that narrow a listing.
FILTER_PARAMS = frozenset(
    [
        "location",
        "locations",
        "country",
        "countries",
        "city",
        "cities",
        "keyword",
        "keywords",
        "q",
        "query",
        "search",
        "department",
        "departments",
    ]
)
# A part of a path that only picks the site's language.
LOCALE = re.compile(r"[a-z]{2}(?:[-_][a-z]{2})?", re.IGNORECASE)
TRACKING_PARAM = re.compile(
    r"utm_.*|gh_src|lever-.*|trk|refid|trackingid", re.IGNORECASE
)
APPLY_STEP = re.compile(r"/(application|apply)$")
# Words of a text that says where to go, not which role is there. Channels write in other languages too.
COMMON_WORDS = frozenset(
    [
        "here",
        "apply",
        "now",
        "more",
        "read",
        "learn",
        "details",
        "link",
        "click",
        "see",
        "open",
        "view",
        "job",
        "jobs",
        "description",
        "vacancy",
        "position",
        "role",
        "career",
        "careers",
        "for",
        "the",
        "to",
        "this",
        "тут",
        "здесь",
        "вот",
        "подробнее",
        "подробности",
        "узнать",
        "читать",
        "смотреть",
        "открыть",
        "ссылка",
        "ссылке",
        "по",
        "на",
        "вакансия",
        "вакансии",
        "вакансию",
        "описание",
        "откликнуться",
        "отклик",
    ]
)
SITE_NAMES = frozenset(["linkedin", "ashby", "greenhouse", "lever", "workable"])
# What a company's name may have on top of its board's slug: "Peec AI" is peec.
COMPANY_SUFFIXES = frozenset(
    ["ai", "inc", "io", "hq", "labs", "app", "gmbh", "ltd", "group"]
)
# A URL without its scheme.
BARE_URL = re.compile(r"\S+\.[^\W\d]{2,}(/\S*)?")


@dataclass(frozen=True)
class BoardVacancy:
    """A vacancy on a board that is read by link. The id is spelled as the board's API spells it."""

    adapter: BoardAdapter
    slug: str
    id: str
    # The board is on Lever's EU instance.
    eu: bool = False


@dataclass(frozen=True)
class VacancyLink:
    url: str
    # The role the link's text names, if it names one.
    title: str | None
    # None for a page that is not on a board read by link.
    board: BoardVacancy | None

    @property
    def page_key(self) -> str:
        """The same for every link to one page: without the scheme, `www.`, the apply step and tracking parameters."""
        parts = urlsplit(self.url)
        path = APPLY_STEP.sub("", parts.path.rstrip("/"))
        query = sorted(
            (name, value)
            for name, value in parse_qsl(parts.query)
            if not TRACKING_PARAM.fullmatch(name)
        )
        return site_host(parts) + path + (f"?{urlencode(query)}" if query else "")


def vacancy_link(url: str, text: str = "") -> VacancyLink | None:
    """The link, if it points to one vacancy and not to a board, a listing, a channel or an article."""
    url = url.strip()
    try:
        parts = urlsplit(url)
        host = site_host(parts)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or host in TELEGRAM_HOSTS:
        return None
    board = board_link(url)
    if isinstance(board, BoardLink) and board.adapter in VACANCY_PATHS:
        vacancy = board_vacancy(board, parts)
        return (
            VacancyLink(url, named_role(text, board.slug), vacancy) if vacancy else None
        )
    if not is_vacancy_page(host, parts):
        return None
    return VacancyLink(url, named_role(text, company_of_host(host)), None)


def site_host(parts: SplitResult) -> str:
    return (parts.hostname or "").removeprefix("www.")


def board_vacancy(board: BoardLink, parts: SplitResult) -> BoardVacancy | None:
    if match := VACANCY_PATHS[board.adapter].fullmatch(parts.path):
        vacancy_id = match[1]
    elif board.adapter == "greenhouse" and parts.path.startswith("/embed/"):
        vacancy_id = parse_qs(parts.query).get("token", [""])[0]
        if not vacancy_id.isdecimal():
            return None
    else:
        return None
    vacancy_id = (
        vacancy_id.upper() if board.adapter == "workable" else vacancy_id.lower()
    )
    return BoardVacancy(board.adapter, board.slug, vacancy_id, board.eu)


def is_vacancy_page(host: str, parts: SplitResult) -> bool:
    """Whether the page looks like one vacancy: on a careers host or past a part of the path such as `jobs`."""
    # Some posts have the query escaped twice. Lists are sent as `cities[]`.
    params = {
        name.lower().removeprefix("amp;").removesuffix("[]")
        for name, _ in parse_qsl(parts.query, keep_blank_values=True)
    }
    if params & EMBEDDED_VACANCY_PARAMS:
        return True
    segments = [segment.lower() for segment in parts.path.split("/") if segment]
    # /jobs/123 is a vacancy whatever the query says.
    is_numbered = (
        len(segments) > 1
        and segments[-2] in LISTING_SEGMENTS
        and segments[-1][0].isdecimal()
    )
    if (
        (params & FILTER_PARAMS and not is_numbered)
        or not segments
        or segments[-1] in LISTING_SEGMENTS
        or all(LOCALE.fullmatch(segment) for segment in segments)
    ):
        return False
    if host in PATH_HOSTS:
        # The first part is the board's slug, or /j/ in Workable's short links to a vacancy.
        return len(segments) > 1 and (
            PATH_HOSTS[host] not in VACANCY_PATHS
            or (PATH_HOSTS[host] == "workable" and segments[0] == "j")
        )
    return (
        CAREERS_HOST.match(host) is not None
        or BREEZY_VACANCY.fullmatch(f"{host}{parts.path.rstrip('/')}") is not None
        or not LISTING_SEGMENTS.isdisjoint(segments[:-1])
    )


def company_of_host(host: str) -> str:
    """The label before the top-level domain: careers.tangem.com is tangem."""
    labels = host.split(".")
    return labels[-2] if len(labels) > 1 else host


def named_role(text: str, company: str) -> str | None:
    """The role the link's text names. None if it only says where to go, is a URL, or names the company or a site."""
    text = " ".join(text.split())
    said = words(text)
    if not said or "://" in text or BARE_URL.fullmatch(text):
        return None
    if said <= COMMON_WORDS | SITE_NAMES or said <= words(company) | COMPANY_SUFFIXES:
        return None
    return text


def words(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", text.lower()))
