import json
from datetime import datetime, timezone

from ai_x_heat.config import config_from_dicts
from ai_x_heat.errors import FetchError
from ai_x_heat.fetch import XClient, classify_tweet, fetch_raw, map_tweet

from helpers import ROOT


def test_classify_reply_over_quote_and_drop_reposts():
    assert classify_tweet({}) == "original"
    assert classify_tweet({"referenced_tweets": [{"type": "quoted"}]}) == "quote"
    assert (
        classify_tweet(
            {"referenced_tweets": [{"type": "replied_to"}, {"type": "quoted"}]}
        )
        == "reply"
    )
    assert classify_tweet({"referenced_tweets": [{"type": "retweeted"}]}) is None


def test_map_tweet_uses_public_metrics_and_note_text():
    mapped = map_tweet(
        {
            "id": "5",
            "text": "short",
            "note_tweet": {"text": "the long text"},
            "created_at": "2026-11-26T00:00:00.000Z",
            "public_metrics": {
                "impression_count": 10,
                "like_count": 2,
                "retweet_count": 3,
                "reply_count": 4,
                "quote_count": 5,
            },
        },
        "sama",
    )
    assert mapped["text"] == "the long text"
    assert mapped["views"] == 10
    assert mapped["reposts"] == 3
    assert mapped["quotes"] == 5
    missing = map_tweet(
        {
            "id": "6",
            "text": "no impressions",
            "public_metrics": {"like_count": 1, "retweet_count": 0, "reply_count": 0, "quote_count": 0},
        },
        "sama",
    )
    assert missing["views"] is None


def test_rate_limit_waits_for_reset_and_honors_retry_after():
    clock = {"t": 1_700_000_000.0}
    slept = []

    def now():
        return clock["t"]

    def sleep(seconds):
        slept.append(seconds)
        clock["t"] += seconds

    calls = {"n": 0}

    def transport(url, headers):
        calls["n"] += 1
        if calls["n"] == 1:
            return (
                429,
                {
                    "x-rate-limit-reset": str(int(clock["t"]) + 100),
                    "retry-after": "5",
                },
                b'{"title":"Too Many Requests"}',
            )
        return (
            200,
            {"x-rate-limit-remaining": "8", "x-rate-limit-reset": "1700000500"},
            b'{"data":[]}',
        )

    client = XClient("test-token", transport=transport, sleep=sleep, now=now)
    assert client.request("/users/by", {"usernames": "sama"}) == {"data": []}
    assert slept == [101]
    assert calls["n"] == 2


def test_remaining_zero_delays_the_next_call_only():
    clock = {"t": 1_700_000_000.0}
    slept = []

    def now():
        return clock["t"]

    def sleep(seconds):
        slept.append(seconds)
        clock["t"] += seconds

    calls = {"n": 0}

    def transport(url, headers):
        calls["n"] += 1
        remaining = "0" if calls["n"] == 1 else "4"
        reset = str(int(clock["t"]) + 50)
        return (
            200,
            {"x-rate-limit-remaining": remaining, "x-rate-limit-reset": reset},
            b'{"data":[]}',
        )

    client = XClient("test-token", transport=transport, sleep=sleep, now=now)
    client.lookup_users(["sama", "karpathy"], batch_size=1)
    assert calls["n"] == 2
    assert slept == [51]


def test_server_errors_back_off_then_succeed():
    clock = {"t": 1_700_000_000.0}
    slept = []
    statuses = [503, 502, 200]

    def transport(url, headers):
        status = statuses.pop(0)
        if status == 200:
            return 200, {}, b'{"meta":{"result_count":0}}'
        return status, {}, b"unavailable"

    def sleep(seconds):
        slept.append(seconds)
        clock["t"] += seconds

    client = XClient("test-token", transport=transport, sleep=sleep, now=lambda: clock["t"])
    assert client.request("/users/by", {"usernames": "sama"})["meta"]["result_count"] == 0
    assert slept == [1, 2]


def test_wait_over_the_cap_raises_without_sleeping():
    def transport(url, headers):
        return (
            429,
            {"x-rate-limit-reset": "1700001000"},
            b'{"title":"Too Many Requests"}',
        )

    client = XClient(
        "test-token",
        transport=transport,
        sleep=lambda seconds: None,
        now=lambda: 1_700_000_000.0,
        max_wait=30,
    )
    try:
        client.request("/users/by", {"usernames": "sama"})
    except FetchError as exc:
        assert "cap" in str(exc)
    else:
        raise AssertionError("expected FetchError")


def test_unauthorized_error_does_not_echo_the_token():
    def transport(url, headers):
        assert headers["Authorization"] == "Bearer super-secret-token"
        assert "super-secret-token" not in url
        return 401, {}, b'{"title":"Unauthorized"}'

    client = XClient("super-secret-token", transport=transport, sleep=lambda s: None, now=lambda: 0)
    try:
        client.request("/users/by", {"usernames": "sama"})
    except FetchError as exc:
        message = str(exc)
    else:
        raise AssertionError("expected FetchError")
    assert "401" in message
    assert "super-secret-token" not in message


def test_pagination_drops_reposts_and_requests_the_timeline_fields():
    seen = []

    def transport(url, headers):
        seen.append(url)
        if "pagination_token" not in url:
            body = {
                "data": [
                    {
                        "id": "1",
                        "text": "hello",
                        "created_at": "2026-11-25T00:00:00.000Z",
                        "public_metrics": {
                            "impression_count": 5,
                            "like_count": 1,
                            "retweet_count": 0,
                            "reply_count": 0,
                            "quote_count": 0,
                        },
                    },
                    {
                        "id": "2",
                        "text": "rt",
                        "referenced_tweets": [{"type": "retweeted", "id": "9"}],
                        "public_metrics": {
                            "impression_count": 1,
                            "like_count": 0,
                            "retweet_count": 0,
                            "reply_count": 0,
                            "quote_count": 0,
                        },
                    },
                ],
                "meta": {"next_token": "abc"},
            }
        else:
            body = {
                "data": [
                    {
                        "id": "3",
                        "text": "short",
                        "note_tweet": {"text": "full note"},
                        "referenced_tweets": [{"type": "quoted", "id": "8"}],
                        "public_metrics": {
                            "like_count": 2,
                            "retweet_count": 0,
                            "reply_count": 1,
                            "quote_count": 0,
                        },
                    }
                ],
                "meta": {},
            }
        return (
            200,
            {"x-rate-limit-remaining": "3", "x-rate-limit-reset": "1999999999"},
            json.dumps(body).encode(),
        )

    client = XClient("test-token", transport=transport, sleep=lambda s: None, now=lambda: 0)
    start = datetime(2026, 11, 24, 13, 0, tzinfo=timezone.utc)
    end = datetime(2026, 12, 1, 12, 59, 30, tzinfo=timezone.utc)
    posts, warnings = client.user_posts("44196397", "sama", start, end)
    assert warnings == []
    assert [post["id"] for post in posts] == ["1", "3"]
    assert posts[1]["type"] == "quote"
    assert posts[1]["text"] == "full note"
    assert posts[1]["views"] is None
    assert "exclude=retweets" in seen[0]
    assert "tweet.fields=" in seen[0]
    assert "public_metrics" in seen[0]
    assert "pagination_token=abc" in seen[1]
    assert "start_time=" in seen[0]
    assert "end_time=" in seen[0]


def test_fetch_raw_clamps_end_time_and_refuses_a_non_numeric_id():
    accounts = {
        "timezone": "Asia/Taipei",
        "window_days": 7,
        "groups": {"lab": {"label_zh": "實驗室"}},
        "accounts": [{"handle": "sama", "display_name": "Sam Altman", "group": "lab"}],
    }
    metrics = {
        "post_types": {"count": ["original", "quote", "reply"], "exclude": ["repost"]},
        "top_post": {"rank_by": "views", "tie_break": ["id"]},
        "heat": {
            "scale": 100,
            "components": [
                {
                    "id": "log_total_views",
                    "source": "total_views",
                    "transform": "log",
                    "weight": 1,
                }
            ],
        },
        "metrics": [
            {
                "id": "total_views",
                "label_zh": "總瀏覽",
                "label_en": "Views",
                "format": "integer",
                "agg": "sum",
                "field": "views",
            }
        ],
        "fetch": {"min_seconds_before_end": 30, "max_pages": 2, "page_size": 100},
    }
    config = config_from_dicts(accounts, metrics)
    as_of = datetime.fromisoformat("2026-12-01T21:00:00+08:00")
    epoch = as_of.timestamp()
    seen = []

    def transport(url, headers):
        seen.append(url)
        if "/tweets" in url:
            return 200, {}, b'{"meta":{"result_count":0}}'
        return (
            200,
            {},
            json.dumps(
                {
                    "data": [
                        {
                            "id": "abc",
                            "username": "sama",
                            "name": "Sam Altman",
                            "public_metrics": {"followers_count": 3},
                        }
                    ]
                }
            ).encode(),
        )

    raw = fetch_raw(
        config,
        "test-token",
        as_of=as_of,
        transport=transport,
        sleep=lambda seconds: None,
        now=lambda: epoch,
    )
    assert raw["example_data"] is False
    assert raw["source"] == "x_api"
    assert raw["posts"] == []
    assert raw["errors"]
    assert "abc" in raw["errors"][0]["message"]
    assert len(seen) == 1


def test_fetch_raw_records_a_clamped_timeline_request():
    accounts = {
        "timezone": "Asia/Taipei",
        "window_days": 7,
        "groups": {"lab": {"label_zh": "實驗室"}},
        "accounts": [{"handle": "sama", "display_name": "Sam Altman", "group": "lab"}],
    }
    metrics = {
        "post_types": {"count": ["original"], "exclude": ["repost"]},
        "top_post": {"rank_by": "views", "tie_break": ["id"]},
        "heat": {
            "scale": 100,
            "components": [
                {"id": "v", "source": "total_views", "transform": "log", "weight": 1}
            ],
        },
        "metrics": [
            {
                "id": "total_views",
                "label_zh": "總瀏覽",
                "label_en": "Views",
                "format": "integer",
                "agg": "sum",
                "field": "views",
            }
        ],
        "fetch": {"min_seconds_before_end": 30},
    }
    config = config_from_dicts(accounts, metrics)
    as_of = datetime.fromisoformat("2026-12-01T21:00:00+08:00")
    seen = []

    def transport(url, headers):
        seen.append(url)
        if "/tweets" in url:
            return 200, {}, b'{"meta":{"result_count":0}}'
        return (
            200,
            {},
            b'{"data":[{"id":"99","username":"sama","name":"Sam","public_metrics":{"followers_count":3}}]}',
        )

    raw = fetch_raw(
        config,
        "test-token",
        as_of=as_of,
        transport=transport,
        now=lambda: as_of.timestamp(),
    )
    timeline = next(url for url in seen if "/tweets" in url)
    assert "end_time=2026-12-01T12%3A59%3A30Z" in timeline
    assert "start_time=2026-11-24T13%3A00%3A00Z" in timeline
    assert raw["users"][0]["followers_count"] == 3
    assert raw["window"]["timezone"] == "Asia/Taipei"
    assert (ROOT / "config" / "accounts.yaml").is_file()
