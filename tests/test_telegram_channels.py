"""Telegram channels on a recorded preview: posts become vacancies, read from what their links lead to."""

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from cv_job_scout.evaluator import ModelCall, SubscriptionLimitError
from cv_job_scout.models import Salary
from cv_job_scout.store import open_store
from cv_job_scout.workspace import load_workspace
from tests.conftest import (
    EU_PRODUCT,
    FIXTURES,
    LINEAR_BOARD,
    SOURCES,
    Scout,
    batch_items,
)
from tests.test_board_adapters import recorded
from tests.test_digest import digest_text

CHANNEL = "telegram:dev_connectablejobs"
PREVIEW_URL = "https://t.me/s/dev_connectablejobs"
# The preview as t.me served it on 2026-10-13: posts 2397 to 2417, all with text.
PREVIEW = (FIXTURES / "telegram_preview.html").read_text(encoding="utf-8")
# The posts of the last seven days.
RECENT_POSTS = [f"{CHANNEL}:{n}" for n in range(2404, 2418)]

POST = f"{CHANNEL}:1"
POST_DATE = datetime(2026, 10, 13, 12, 0, tzinfo=UTC)
TYPEFORM_LINK = "https://job-boards.greenhouse.io/typeform/jobs/8134637"
TYPEFORM_API = "https://boards-api.greenhouse.io/v1/boards/typeform/jobs/8134637"
TYPEFORM_KEY = "greenhouse:typeform:8134637"
METABASE_ID = "85f454d8-e795-4978-8a2b-4b8bfa7d7c37"
ACME_LINK = "https://careers.acme.com/jobs/backend-engineer?utm_source=tg"
ACME_KEY = "careers.acme.com/jobs/backend-engineer"
ACME_POSTING = {
    "@context": "https://schema.org",
    "@type": "JobPosting",
    "title": "Backend Engineer",
    "hiringOrganization": {"@type": "Organization", "name": "Acme &amp; Co"},
    "datePosted": "2026-10-10",
    "description": "&lt;p&gt;Build APIs&lt;/p&gt;\n&lt;ul&gt;&lt;li&gt;Python&lt;/li&gt;&lt;/ul&gt;",
    "jobLocationType": "TELECOMMUTE",
    "jobLocation": {
        "@type": "Place",
        "address": {"addressLocality": "Porto", "addressCountry": "PT"},
    },
    "applicantLocationRequirements": [{"@type": "Country", "name": "Spain"}],
    "baseSalary": {
        "currency": "EUR",
        "value": {"minValue": 60000, "maxValue": 80000, "unitText": "YEAR"},
    },
}
ROLE = {"title": "Platform Engineer", "company": "Acme", "text": "Acme hires. Go."}


def page(*postings: object) -> str:
    scripts = "".join(
        f'<script type="application/ld+json">{json.dumps(posting)}</script>'
        for posting in postings
    )
    return f"<html><head>{scripts}</head><body><h1>Job</h1></body></html>"


def post_html(
    number: int, text: str, *links: tuple[str, str], at: datetime = POST_DATE
) -> str:
    anchors = " ".join(f'<a href="{url}">{said}</a>' for said, url in links)
    return (
        f'<div class="tgme_widget_message" data-post="dev_connectablejobs/{number}">'
        f'<div class="tgme_widget_message_text">{text} {anchors}</div>'
        '<a class="tgme_widget_message_date" href="https://t.me/x">'
        f'<time datetime="{at.isoformat()}">12:00</time></a></div>'
    )


@pytest.fixture
def channel(scout: Scout) -> Scout:
    """The workspace reads the channel only."""
    (scout.folder / "sources.toml").write_text(
        '[[telegram]]\nchannel = "dev_connectablejobs"\n', encoding="utf-8"
    )
    scout.boards.answers = {PREVIEW_URL: PREVIEW}
    scout.clock.current = datetime(2026, 10, 13, 16, 0, tzinfo=UTC)
    return scout


def publish(scout: Scout, *posts: str) -> None:
    scout.boards.answers[PREVIEW_URL] = "<html>" + "".join(posts) + "</html>"


def sent_posts(scout: Scout) -> dict[str, dict[str, Any]]:
    return {
        post["key"]: post
        for call in scout.evaluator.calls
        if call.stage == "posts"
        for post in batch_items(call)
    }


def add_source(scout: Scout, table: str) -> None:
    with (scout.folder / "sources.toml").open("a", encoding="utf-8") as file:
        file.write(table)


def test_a_recorded_preview_is_read_into_posts_with_their_vacancy_links(
    channel: Scout,
) -> None:
    assert channel.run().failures == []

    posts = sent_posts(channel)
    # The older posts are over max_age_days.
    assert sorted(posts) == RECENT_POSTS
    peec = posts[f"{CHANNEL}:2415"]
    assert peec["text"].startswith("Senior Frontend Engineer в Peec AI\n\n📍Берлин")
    assert "тут [link 1]" in peec["text"]
    assert "Senior Data Scientist [link 2]" in peec["text"]
    # The article about the company is no vacancy.
    assert peec["links"] == [
        {"number": 1, "title": None},
        {"number": 2, "title": "Senior Data Scientist"},
        {"number": 3, "title": "Senior Fullstack Engineer"},
        {"number": 4, "title": "Engineering Manager (Data Science)"},
    ]
    # Links to boards and filtered listings.
    assert posts[f"{CHANNEL}:2406"]["links"] == []
    # None of them has a vacancy for the model.
    assert channel.vacancies() == {}


def test_a_post_without_a_link_becomes_the_vacancies_the_model_finds_in_it(
    channel: Scout,
) -> None:
    publish(channel, post_html(1, "Acme hires"))
    channel.evaluator.posts = {
        POST: [
            ROLE
            | {
                "location": "Porto",
                "workplace_type": "hybrid",
                "salary": {"min": 5000, "max": None, "currency": "EUR"}
                | {"period": "month"},
            },
            ROLE | {"title": "Designer"},
        ]
    }

    channel.run()

    assert channel.statuses() == {f"{POST}:1": "scored", f"{POST}:2": "scored"}
    vacancy = channel.vacancies()[f"{POST}:1"]
    assert vacancy.source == CHANNEL
    assert vacancy.url == "https://t.me/dev_connectablejobs/1"
    assert (vacancy.title, vacancy.company) == ("Platform Engineer", "Acme")
    assert vacancy.text == "Acme hires. Go."
    assert (vacancy.location, vacancy.workplace_type) == ("Porto", "hybrid")
    assert vacancy.salary == Salary(min=5000, max=None, currency="EUR", period="month")
    assert vacancy.published_at == POST_DATE


def test_a_link_to_a_board_is_read_through_its_adapter(channel: Scout) -> None:
    metabase = recorded("lever_metabase_85f454d8.json")
    blueground = recorded("workable_blueground_DF694D45CA.json")
    publish(
        channel,
        post_html(
            1,
            "Three roles",
            ("here", TYPEFORM_LINK),
            ("here", f"https://jobs.eu.lever.co/metabase/{METABASE_ID}"),
            ("here", "https://apply.workable.com/blueground/j/DF694D45CA/"),
        ),
    )
    channel.boards.answers |= {
        TYPEFORM_API: recorded("greenhouse_typeform_8134637.json"),
        f"https://api.eu.lever.co/v0/postings/metabase/{METABASE_ID}": metabase,
        "https://apply.workable.com/api/v2/accounts/blueground/jobs/DF694D45CA": blueground,
    }
    channel.evaluator.posts = {POST: [ROLE | {"link": n} for n in (1, 2, 3)]}

    assert channel.run().failures == []

    vacancies = channel.vacancies()
    assert set(vacancies) == {
        TYPEFORM_KEY,
        f"lever:metabase:{METABASE_ID}",
        "workable:blueground:DF694D45CA",
    }
    typeform = vacancies[TYPEFORM_KEY]
    assert typeform.title == recorded("greenhouse_typeform_8134637.json")["title"]
    assert typeform.text != ROLE["text"]
    assert typeform.source == CHANNEL
    # The board is not among the sources: the post knows the name better than the slug does.
    assert typeform.company == "Acme"


def test_an_ashby_board_is_requested_once_for_all_its_links(
    channel: Scout, ashby_linear: dict[str, Any]
) -> None:
    listed = ashby_linear["jobs"][0]
    unlisted = next(job for job in ashby_linear["jobs"] if not job["isListed"])
    channel.boards.answers[LINEAR_BOARD] = ashby_linear
    publish(
        channel,
        post_html(
            1, "One", ("here", f"https://jobs.ashbyhq.com/Linear/{listed['id']}")
        ),
        post_html(
            2, "Two", ("here", f"https://jobs.ashbyhq.com/linear/{unlisted['id']}")
        ),
    )
    channel.evaluator.posts = {
        POST: [ROLE | {"link": 1}],
        f"{CHANNEL}:2": [ROLE | {"link": 1}],
    }

    channel.run()

    assert {key: v.title for key, v in channel.vacancies().items()} == {
        f"ashby:linear:{listed['id']}": listed["title"],
        f"ashby:linear:{unlisted['id']}": unlisted["title"],
    }
    assert channel.boards.requested.count(LINEAR_BOARD) == 1


def test_a_link_to_a_polled_board_is_the_vacancy_already_seen(
    channel: Scout, ashby_linear: dict[str, Any]
) -> None:
    add_source(channel, SOURCES.replace('"linear"', '"Linear"'))
    board = LINEAR_BOARD.replace("linear", "Linear")
    channel.boards.answers[board] = ashby_linear
    publish(channel, post_html(1, "Nothing here"))
    channel.run()
    before = channel.statuses()
    channel.boards.requested.clear()
    product = EU_PRODUCT.rpartition(":")[2]
    publish(
        channel,
        post_html(2, "One", ("here", f"https://jobs.ashbyhq.com/linear/{product}")),
    )
    channel.evaluator.posts = {f"{CHANNEL}:2": [ROLE | {"link": 1}]}

    channel.run()

    assert channel.statuses() == before
    assert channel.vacancies()[f"ashby:Linear:{product}"].source == "ashby:Linear"
    # The link itself was not read.
    assert sorted(channel.boards.requested) == sorted([board, PREVIEW_URL])


def test_a_page_is_read_by_its_json_ld(channel: Scout) -> None:
    publish(channel, post_html(1, "Acme", ("here", ACME_LINK)))
    channel.boards.answers[ACME_LINK] = page(
        {
            "@context": "https://schema.org",
            "@graph": [{"@type": "WebSite"}, ACME_POSTING],
        }
    ).replace("<head>", '<head><script type="application/ld+json">{broken</script>')
    channel.evaluator.posts = {POST: [ROLE | {"link": 1}]}

    channel.run()

    vacancy = channel.vacancies()[ACME_KEY]
    assert vacancy.source == CHANNEL
    assert vacancy.url == ACME_LINK
    assert (vacancy.title, vacancy.company) == ("Backend Engineer", "Acme & Co")
    assert vacancy.location == "Porto, PT; Spain"
    assert vacancy.is_remote is True
    assert vacancy.published_at == datetime(2026, 10, 10, tzinfo=UTC)
    assert vacancy.text == "Build APIs\n- Python"
    assert vacancy.salary == Salary(min=60000, max=80000, currency="EUR", period="year")


def test_a_page_s_redirects_are_followed(channel: Scout) -> None:
    publish(channel, post_html(1, "Acme", ("here", ACME_LINK)))
    channel.boards.answers |= {
        ACME_LINK: httpx.Response(301, headers={"Location": "/en/backend"}),
        "https://careers.acme.com/en/backend": page(ACME_POSTING),
    }
    channel.evaluator.posts = {POST: [ROLE | {"link": 1}]}

    channel.run()

    assert channel.vacancies()[ACME_KEY].title == "Backend Engineer"


@pytest.mark.parametrize(
    "answer",
    [
        page(),
        page(ACME_POSTING, ACME_POSTING | {"title": "Designer"}),
        page(ACME_POSTING | {"description": ""}),
        404,
        503,
    ],
    ids=["no JSON-LD", "a listing", "no description", "404", "503"],
)
def test_an_unread_link_leaves_the_vacancy_of_the_post_and_is_counted(
    channel: Scout, answer: object
) -> None:
    publish(channel, post_html(1, "Acme", ("here", ACME_LINK)))
    channel.boards.answers[ACME_LINK] = answer
    channel.evaluator.posts = {
        POST: [ROLE | {"link": 1, "text": "Acme hires. Apply here [link 1]"}]
    }

    result = channel.run()

    # It is no failure of the source.
    assert result.failures == []
    assert list(channel.vacancies()) == [f"{POST}:1"]
    vacancy = channel.vacancies()[f"{POST}:1"]
    assert (vacancy.title, vacancy.url) == ("Platform Engineer", ACME_LINK)
    assert vacancy.text == "Acme hires. Apply here"
    assert digest_text(channel).endswith(
        f"\n\n**⚙️ Service**\n- {CHANNEL}: 1 link not read\n"
    )

    channel.run()

    assert "not read" not in digest_text(channel)


def test_a_board_that_fails_leaves_the_link_unread(channel: Scout) -> None:
    publish(channel, post_html(1, "Acme", ("here", TYPEFORM_LINK)))
    channel.boards.answers[TYPEFORM_API] = 503
    channel.evaluator.posts = {POST: [ROLE | {"link": 1}]}

    channel.run()

    assert list(channel.vacancies()) == [f"{POST}:1"]
    assert "1 link not read" in digest_text(channel)


@pytest.mark.parametrize(
    ("link", "answers", "key"),
    [
        (TYPEFORM_LINK, {}, TYPEFORM_KEY),
        (
            f"https://jobs.ashbyhq.com/linear/{METABASE_ID}",
            {LINEAR_BOARD: {"jobs": []}},
            f"ashby:linear:{METABASE_ID}",
        ),
    ],
    ids=["404", "gone from its Ashby board"],
)
def test_a_vacancy_its_board_no_longer_has_is_closed_silently(
    channel: Scout, link: str, answers: dict[str, object], key: str
) -> None:
    publish(channel, post_html(1, "Acme", ("here", link)))
    channel.boards.answers |= answers
    channel.evaluator.posts = {POST: [ROLE | {"link": 1}]}

    assert channel.run().failures == []

    assert channel.statuses() == {key: "closed"}
    assert channel.evaluator.keys("triage") == []
    assert digest_text(channel) == "No new matches (0 reviewed)\n"


def test_the_post_s_date_stands_in_for_a_missing_one(channel: Scout) -> None:
    publish(channel, post_html(1, "Acme", ("here", ACME_LINK)))
    undated = {k: v for k, v in ACME_POSTING.items() if k != "datePosted"}
    channel.boards.answers[ACME_LINK] = page(undated)
    channel.evaluator.posts = {POST: [ROLE | {"link": 1}]}

    channel.run()

    assert channel.vacancies()[ACME_KEY].published_at == POST_DATE


def test_hard_conditions_apply_to_the_vacancies_of_posts(channel: Scout) -> None:
    publish(channel, post_html(1, "Acme", ("here", ACME_LINK)))
    channel.boards.answers[ACME_LINK] = page(
        ACME_POSTING | {"datePosted": "2026-08-01T10:00:00Z"}
    )
    channel.evaluator.posts = {POST: [ROLE | {"link": 1}]}

    channel.run()

    assert channel.statuses() == {ACME_KEY: "filtered"}


def test_a_post_is_parsed_once(channel: Scout) -> None:
    publish(channel, post_html(1, "Acme"))
    channel.run()
    publish(channel, post_html(1, "Acme"), post_html(2, "Globex"))

    channel.run()

    assert channel.evaluator.keys("posts") == [[POST], [f"{CHANNEL}:2"]]


def test_posts_of_a_failed_batch_wait_for_the_next_run(channel: Scout) -> None:
    publish(channel, post_html(1, "Acme"))
    channel.evaluator.failing = {"posts"}
    assert channel.run().failures == ["posts batch 1: claude is down"]
    # The preview shows only the latest posts.
    publish(channel, post_html(2, "Globex"))
    channel.evaluator.failing = set()

    channel.run()

    # The failed batch was tried twice.
    assert channel.evaluator.keys("posts") == [
        [POST],
        [POST],
        [POST, f"{CHANNEL}:2"],
    ]


def test_a_subscription_limit_while_parsing_posts_stops_every_later_call(
    channel: Scout, ashby_linear: dict[str, Any]
) -> None:
    add_source(channel, SOURCES)
    channel.boards.answers[LINEAR_BOARD] = ashby_linear
    publish(channel, post_html(1, "Acme"))

    def limited(_call: ModelCall, _answer: object) -> object:
        raise SubscriptionLimitError("You've hit your limit")

    channel.evaluator.distort = limited

    assert channel.run().failures == ["model calls stopped: You've hit your limit"]

    assert [call.stage for call in channel.evaluator.calls] == ["posts"]
    channel.evaluator.distort = lambda _call, answer: answer
    channel.evaluator.calls.clear()
    channel.run()
    assert channel.evaluator.keys("posts") == [[POST]]


def test_a_link_number_the_post_does_not_have_fails_the_batch(channel: Scout) -> None:
    publish(channel, post_html(1, "Acme", ("here", ACME_LINK)))
    channel.evaluator.posts = {POST: [ROLE | {"link": 2}]}

    [failure] = channel.run().failures

    assert failure == f"posts batch 1: {POST} has no link 2"
    assert channel.vacancies() == {}


def test_a_link_given_to_two_roles_is_read_for_the_first(channel: Scout) -> None:
    publish(channel, post_html(1, "Acme", ("here", ACME_LINK)))
    channel.boards.answers[ACME_LINK] = page(ACME_POSTING)
    channel.evaluator.posts = {
        POST: [ROLE | {"link": 1}, ROLE | {"title": "Designer", "link": 1}]
    }

    channel.run()

    assert {key: v.title for key, v in channel.vacancies().items()} == {
        ACME_KEY: "Backend Engineer",
        f"{POST}:2": "Designer",
    }


def test_a_dropped_vacancy_posted_again_with_changes_is_new_again(
    channel: Scout,
) -> None:
    publish(channel, post_html(1, "Acme", ("here", ACME_LINK)))
    channel.boards.answers[ACME_LINK] = page(ACME_POSTING)
    channel.evaluator.posts = {
        f"{CHANNEL}:{number}": [ROLE | {"link": 1}] for number in (1, 2, 3)
    }
    channel.evaluator.rejected = {ACME_KEY: "unwanted_domain"}
    channel.run()
    channel.evaluator.rejected = {}

    publish(channel, post_html(2, "Acme again", ("here", ACME_LINK)))
    channel.run()
    assert channel.statuses() == {ACME_KEY: "triaged_out"}

    channel.boards.answers[ACME_LINK] = page(ACME_POSTING | {"title": "Go Engineer"})
    publish(channel, post_html(3, "Acme once more", ("here", ACME_LINK)))
    channel.run()

    assert channel.statuses() == {ACME_KEY: "scored"}
    assert channel.vacancies()[ACME_KEY].title == "Go Engineer"


def test_a_vacancy_posted_again_counts_as_listed_again(channel: Scout) -> None:
    publish(channel, post_html(1, "Acme", ("here", ACME_LINK)))
    channel.boards.answers[ACME_LINK] = page(ACME_POSTING)
    channel.evaluator.posts = {
        f"{CHANNEL}:{number}": [ROLE | {"link": 1}] for number in (1, 2)
    }
    channel.run()
    channel.clock.current += timedelta(days=50)
    later = channel.clock.current
    publish(channel, post_html(2, "Again", ("here", ACME_LINK), at=later))

    channel.run()

    with open_store(load_workspace(channel.folder).db_path) as store:
        assert [v.key for v in store.judged(later)] == [ACME_KEY]


def test_a_post_is_read_without_photos_and_the_posts_it_quotes(channel: Scout) -> None:
    photo = post_html(1, "").replace("tgme_widget_message_text", "photo")
    reply = post_html(2, "Also a QA").replace(
        '<div class="tgme_widget_message_text">',
        '<div class="tgme_widget_message_text js-message_reply_text">Quoted</div>'
        '<div class="tgme_widget_message_text">',
    )
    publish(channel, photo, reply)

    channel.run()

    posts = sent_posts(channel)
    assert {key: post["text"] for key, post in posts.items()} == {
        f"{CHANNEL}:2": "Also a QA"
    }


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (503, "HTTP 503"),
        (
            httpx.Response(302, headers={"Location": "https://t.me/x"}),
            "unexpected answer: ValueError: the channel has no public preview",
        ),
        (
            "<html></html>",
            "unexpected answer: ValueError: no posts in the channel's preview",
        ),
    ],
)
def test_a_channel_that_cannot_be_read_is_a_failed_source(
    channel: Scout, answer: object, reason: str
) -> None:
    channel.boards.answers[PREVIEW_URL] = answer

    assert channel.run().failures == [f"{CHANNEL}: {reason}"]


def test_a_disabled_channel_is_not_read(channel: Scout) -> None:
    add_source(channel, "enabled = false\n")

    channel.run()

    assert channel.boards.requested == []


def test_the_posts_prompt_is_generic(channel: Scout) -> None:
    channel.run()

    [call] = [call for call in channel.evaluator.calls if call.stage == "posts"][:1]
    prompt = call.system_prompt_file.read_text(encoding="utf-8")
    assert call.model == "haiku"
    assert "[link 1]" in prompt
    assert "Lisbon" not in prompt


def test_a_board_that_lists_a_dropped_vacancy_of_a_post_with_changes_makes_it_new(
    channel: Scout, ashby_linear: dict[str, Any]
) -> None:
    [product] = [job for job in ashby_linear["jobs"] if EU_PRODUCT.endswith(job["id"])]
    ashby_linear["jobs"] = [product]
    channel.boards.answers[LINEAR_BOARD] = ashby_linear
    link = f"https://jobs.ashbyhq.com/linear/{product['id']}"
    publish(channel, post_html(1, "Linear", ("here", link)))
    channel.evaluator.posts = {POST: [ROLE | {"link": 1, "company": "Linear"}]}
    channel.evaluator.rejected = {EU_PRODUCT: "unwanted_domain"}
    channel.run()
    add_source(channel, SOURCES)
    channel.run()
    assert channel.statuses() == {EU_PRODUCT: "triaged_out"}

    product["title"] = "Staff Product Engineer"
    channel.evaluator.rejected = {}
    channel.run()

    assert channel.statuses() == {EU_PRODUCT: "scored"}
    assert channel.vacancies()[EU_PRODUCT].title == "Staff Product Engineer"


def test_what_only_the_post_says_is_no_change_of_a_dropped_vacancy(
    channel: Scout,
) -> None:
    bare = {
        name: value
        for name, value in ACME_POSTING.items()
        if name not in ("datePosted", "hiringOrganization")
    }
    channel.boards.answers[ACME_LINK] = page(bare)
    publish(channel, post_html(1, "Acme", ("here", ACME_LINK)))
    channel.evaluator.posts = {
        POST: [ROLE | {"link": 1}],
        f"{CHANNEL}:2": [ROLE | {"link": 1, "company": "Acme Inc."}],
    }
    channel.evaluator.rejected = {ACME_KEY: "unwanted_domain"}
    channel.run()
    channel.evaluator.rejected = {}
    channel.clock.current += timedelta(days=1)
    later = channel.clock.current
    publish(channel, post_html(2, "Again", ("here", ACME_LINK), at=later))

    channel.run()

    assert channel.statuses() == {ACME_KEY: "triaged_out"}


def test_a_vacancy_without_a_title_fails_the_batch(channel: Scout) -> None:
    publish(channel, post_html(1, "Acme"))
    channel.evaluator.posts = {POST: [ROLE | {"title": " "}]}

    [failure] = channel.run().failures

    assert failure.startswith("posts batch 1: results.0.vacancies.0.title: ")
