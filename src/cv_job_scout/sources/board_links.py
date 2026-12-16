"""Which board a URL points to: the board itself or any page inside it, such as a vacancy."""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlsplit

from cv_job_scout.sources.config import BoardAdapter


@dataclass(frozen=True)
class BoardLink:
    adapter: BoardAdapter
    slug: str
    # The board is on Lever's EU instance.
    eu: bool = False

    @property
    def is_guess(self) -> bool:
        """Told only by its path, which looks like a Teamtailor careers site on the company's own domain."""
        return self.adapter == "teamtailor" and not self.slug.endswith(TEAMTAILOR_HOSTS)


@dataclass(frozen=True)
class RecruiteeSite:
    """A Recruitee careers site on the company's own domain. Its slug is not in the URL, only in what its API answers."""

    host: str


# Boards at <host>/<slug>.
PATH_HOSTS: dict[str, BoardAdapter] = {
    "jobs.ashbyhq.com": "ashby",
    "job-boards.greenhouse.io": "greenhouse",
    "job-boards.eu.greenhouse.io": "greenhouse",
    "boards.greenhouse.io": "greenhouse",
    "boards.eu.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever",
    "jobs.eu.lever.co": "lever",
    "apply.workable.com": "workable",
    "ats.rippling.com": "rippling",
    "jobs.gem.com": "gem",
}
TEAMTAILOR_HOSTS = ".teamtailor.com"
# Boards at <slug>.<domain>.
SUBDOMAIN_HOSTS: dict[str, BoardAdapter] = {
    "recruitee.com": "recruitee",
    "jobs.personio.de": "personio",
    "jobs.personio.com": "personio",
    "freshteam.com": "freshteam",
    "bamboohr.com": "bamboohr",
    "breezy.hr": "breezy",
}
# Subdomains the ATSs keep for themselves.
RESERVED_SUBDOMAINS = frozenset({"www", "app", "api"})
# Their slugs mean the same in any case and are kept in lower case. The others' APIs tell the case apart.
LOWER_CASE_SLUGS: frozenset[BoardAdapter] = frozenset(
    {"ashby", "greenhouse", "workable"}
)
# First parts of a path that are not a slug: greenhouse.io/embed/…, apply.workable.com/j/<vacancy>.
NOT_SLUGS: dict[BoardAdapter, str] = {"greenhouse": "embed", "workable": "j"}
# A language before the rest of the path: ats.rippling.com/en-GB/<slug>.
LOCALE = re.compile(r"[a-z]{2}-[A-Z]{2}")
# Pages of careers sites that are on the company's own domain. Teamtailor: /jobs, /jobs/<id>-<title>.
TEAMTAILOR_PATH = re.compile(
    r"(?:/[a-z]{2}(?:-[A-Z]{2})?)?/jobs(?:/\d+-[^/]+(?:/.*)?)?/?"
)
# Recruitee: /o/<vacancy>, /l/<language>/o/<vacancy>.
RECRUITEE_PATH = re.compile(r"(?:/l/[^/]+)?/o/[^/]+(?:/.*)?")
# First parts of a careers site's host that do not name the company: careers.acme.com.
CAREERS_SUBDOMAINS = frozenset({"www", "career", "careers", "job", "jobs", "work"})


def board_link(url: str) -> BoardLink | RecruiteeSite | None:
    """The board, or None if the URL is not recognized as a page of one.

    A site on a company's own domain is told by its path alone, so it may turn out to be no board.
    """
    url = url.strip()
    try:
        parts = urlsplit(url if "://" in url else f"https://{url}")
        host = parts.hostname or ""
    except ValueError:
        return None
    if adapter := PATH_HOSTS.get(host):
        slug = path_slug(adapter, parts.path, parts.query)
        return BoardLink(adapter, slug, eu=host == "jobs.eu.lever.co") if slug else None
    subdomain, _, domain = host.partition(".")
    if adapter := SUBDOMAIN_HOSTS.get(domain):
        return (
            None if subdomain in RESERVED_SUBDOMAINS else BoardLink(adapter, subdomain)
        )
    if host.endswith(TEAMTAILOR_HOSTS):
        return (
            None if subdomain in RESERVED_SUBDOMAINS else BoardLink("teamtailor", host)
        )
    if not is_not_of_an_ats(host):
        return None
    if TEAMTAILOR_PATH.fullmatch(parts.path):
        return BoardLink("teamtailor", host)
    if RECRUITEE_PATH.fullmatch(parts.path):
        return RecruiteeSite(host)
    return None


def path_slug(adapter: BoardAdapter, path: str, query: str) -> str | None:
    segments = [segment for segment in path.split("/") if segment]
    if adapter == "rippling" and segments and LOCALE.fullmatch(segments[0]):
        segments = segments[1:]
    if not segments:
        return None
    slug = unquote(segments[0])
    if slug == NOT_SLUGS.get(adapter):
        # Greenhouse's embedded pages name the board in the query.
        slug = parse_qs(query).get("for", [""])[0] if adapter == "greenhouse" else ""
    # Characters that would change the API's address the slug is put into.
    if not slug or set("/?#%") & set(slug):
        return None
    return slug.lower() if adapter in LOWER_CASE_SLUGS else slug


def is_not_of_an_ats(host: str) -> bool:
    """A domain name of a site that is not an ATS's own."""
    ats_domains = [*PATH_HOSTS, *SUBDOMAIN_HOSTS, "teamtailor.com"]
    return "." in host and not any(
        host == domain or host.endswith(f".{domain}") for domain in ats_domains
    )


def company_of_slug(link: BoardLink) -> str:
    """A name made of the slug: "social-discovery" is "Social Discovery". Teamtailor's slug is a whole host."""
    name = link.slug
    if link.adapter == "teamtailor":
        labels = name.split(".")
        name = labels[1] if labels[0] in CAREERS_SUBDOMAINS else labels[0]
    name = re.sub(r"[-_\s]+", " ", name).strip() or link.slug
    # A slug with capitals is already spelled as the company wants: "AIFund".
    return name.title() if name.islower() else name
