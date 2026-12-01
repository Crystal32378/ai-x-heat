"""Fetch a raw bundle from the official X API v2.

The bearer token is read by the CLI from the environment (X_BEARER_TOKEN).
This module never prints it and never accepts it as a URL parameter.
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from ai_x_heat.config import DashboardConfig
from ai_x_heat.errors import FetchError

API_ROOT = "https://api.x.com/2"
USER_ID = re.compile(r"^\d{1,19}$")
TWEET_FIELDS = (
    "id,text,created_at,author_id,public_metrics,"
    "referenced_tweets,note_tweet,conversation_id"
)


class XClient:
    """Thin GET client with per-endpoint rate-limit waiting and retries."""

    def __init__(
        self,
        token: str,
        *,
        transport=None,
        sleep=None,
        now=None,
        page_size: int = 100,
        max_pages: int = 10,
        max_retries: int = 5,
        max_wait: int = 960,
        base_url: str = API_ROOT,
    ):
        self.token = token.strip()
        if not self.token:
            raise FetchError("X_BEARER_TOKEN is empty.")
        self.transport = transport or urllib_transport
        self.sleep = sleep or time.sleep
        self.now = now or time.time
        self.page_size = page_size
        self.max_pages = max_pages
        self.max_retries = max_retries
        self.max_wait = max_wait
        self.base_url = base_url.rstrip("/")
        self._not_before: dict[str, float] = {}

    def request(self, path: str, params: dict) -> dict:
        bucket = _bucket_for(path)
        last_status = None
        for attempt in range(self.max_retries):
            self._wait_until_allowed(bucket)
            url = build_url(self.base_url, path, params)
            status, headers, body = self.transport(url, self._headers())
            headers = {str(key).lower(): value for key, value in dict(headers).items()}
            last_status = status
            if status == 200:
                self._remember_limit(bucket, headers)
                return _decode_json(body)
            if status == 401:
                raise FetchError(
                    "X API returned 401. Check X_BEARER_TOKEN in the environment "
                    "(see .env.example). The token value is not printed."
                )
            if status == 403:
                raise FetchError(
                    "X API returned 403. This token's access tier cannot call "
                    f"that endpoint. Body: {_excerpt(body)}"
                )
            if status == 429 or status in {500, 502, 503, 504}:
                delay = self._retry_delay(headers, attempt, rate_limited=(status == 429))
                self._not_before[bucket] = self.now() + delay
                self._sleep_limited(delay)
                continue
            raise FetchError(f"X API returned {status}. Body: {_excerpt(body)}")
        raise FetchError(
            f"X API still failing after {self.max_retries} attempts "
            f"(last status {last_status})."
        )

    def lookup_users(
        self, usernames: list[str], *, batch_size: int = 100
    ) -> tuple[dict[str, dict], list[dict]]:
        found: dict[str, dict] = {}
        errors: list[dict] = []
        for batch in _chunks([name for name in usernames if name], batch_size):
            payload = self.request(
                "/users/by",
                {
                    "usernames": ",".join(batch),
                    "user.fields": "public_metrics,name,username",
                },
            )
            for user in payload.get("data") or []:
                metrics = user.get("public_metrics") or {}
                record = {
                    "id": str(user.get("id") or ""),
                    "username": user.get("username") or "",
                    "name": user.get("name") or "",
                    "followers_count": metrics.get("followers_count"),
                }
                if record["username"]:
                    found[record["username"].casefold()] = record
            for error in payload.get("errors") or []:
                errors.append(
                    {
                        "handle": error.get("value") or error.get("resource_id"),
                        "message": error.get("detail")
                        or error.get("title")
                        or "User lookup failed.",
                    }
                )
        return found, errors

    def user_posts(
        self, user_id: str, username: str, start: datetime, end: datetime
    ) -> tuple[list[dict], list[str]]:
        if not USER_ID.fullmatch(str(user_id)):
            raise FetchError(f"Refusing to call the X API with user id {user_id!r}.")
        posts: list[dict] = []
        warnings: list[str] = []
        token = None
        pages = 0
        while True:
            if pages >= self.max_pages:
                warnings.append(
                    f"{username}: stopped after {self.max_pages} pages; "
                    "older posts in the window were not fetched."
                )
                break
            pages += 1
            params = {
                "max_results": str(self.page_size),
                "start_time": to_api_time(start),
                "end_time": to_api_time(end),
                "exclude": "retweets",
                "tweet.fields": TWEET_FIELDS,
            }
            if token:
                params["pagination_token"] = token
            payload = self.request(f"/users/{user_id}/tweets", params)
            for tweet in payload.get("data") or []:
                mapped = map_tweet(tweet, username)
                if mapped is not None:
                    posts.append(mapped)
            token = (payload.get("meta") or {}).get("next_token")
            if not token:
                break
        return posts, warnings

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
            "User-Agent": "ai-x-heat/0.1",
        }

    def _wait_until_allowed(self, bucket: str) -> None:
        delay = self._not_before.get(bucket, 0.0) - self.now()
        if delay > 0:
            self._sleep_limited(delay)

    def _remember_limit(self, bucket: str, headers: dict) -> None:
        remaining = _optional_int(headers.get("x-rate-limit-remaining"))
        reset = _optional_int(headers.get("x-rate-limit-reset"))
        if remaining is not None and remaining <= 0 and reset is not None:
            self._not_before[bucket] = float(reset) + 1

    def _retry_delay(self, headers: dict, attempt: int, *, rate_limited: bool) -> float:
        if not rate_limited:
            return float(2**attempt)
        now = self.now()
        candidates: list[float] = []
        reset = _optional_int(headers.get("x-rate-limit-reset"))
        retry_after = _optional_int(headers.get("retry-after"))
        if reset is not None:
            candidates.append(reset - now + 1)
        if retry_after is not None:
            candidates.append(float(retry_after))
        delay = max(candidates) if candidates else min(60 * (2**attempt), 480)
        return 1.0 if delay < 1 else delay

    def _sleep_limited(self, delay: float) -> None:
        if delay > self.max_wait:
            raise FetchError(
                f"Rate limit asks for a {delay:.0f}s wait, over the configured "
                f"cap of {self.max_wait}s. Rerun after the window resets."
            )
        self.sleep(delay)


def fetch_raw(
    config: DashboardConfig,
    token: str,
    *,
    as_of: datetime | None = None,
    transport=None,
    sleep=None,
    now=None,
) -> dict:
    timezone_name = config.timezone
    tz = ZoneInfo(timezone_name)
    moment = as_of.astimezone(tz) if as_of is not None else datetime.now(tz)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=tz)
    window_end = moment
    window_start = window_end - timedelta(days=config.window_days)
    clock = now or time.time
    request_epoch = float(clock())
    latest = datetime.fromtimestamp(request_epoch, timezone.utc) - timedelta(
        seconds=config.fetch.min_seconds_before_end
    )
    api_end = min(window_end.astimezone(timezone.utc), latest)
    api_start = window_start.astimezone(timezone.utc)
    if api_start >= api_end:
        raise FetchError(
            "The window ends before the X API will accept an end_time. "
            "Pass an earlier --as-of, or wait and rerun."
        )

    client = XClient(
        token,
        transport=transport,
        sleep=sleep,
        now=clock,
        page_size=config.fetch.page_size,
        max_pages=config.fetch.max_pages,
        max_wait=config.fetch.max_rate_limit_wait_seconds,
    )
    found, errors = client.lookup_users([account.handle for account in config.accounts])
    posts: list[dict] = []
    warnings: list[str] = []
    for account in config.accounts:
        user = found.get(account.handle.casefold())
        if user is None:
            already = any(
                str(item.get("handle") or "").casefold() == account.handle.casefold()
                for item in errors
            )
            if not already:
                errors.append(
                    {
                        "handle": account.handle,
                        "message": "User lookup returned no user.",
                    }
                )
            continue
        try:
            user_posts, user_warnings = client.user_posts(
                user["id"], account.handle, api_start, api_end
            )
        except FetchError as exc:
            errors.append({"handle": account.handle, "message": str(exc)})
            continue
        posts.extend(user_posts)
        warnings.extend(user_warnings)
        if any(post.get("views") is None for post in user_posts):
            warnings.append(
                f"{account.handle}: at least one post has no impression_count. "
                "That account is left out of the heat score."
            )

    fetched_at = datetime.fromtimestamp(request_epoch, timezone.utc).astimezone(tz)
    return {
        "schema_version": 1,
        "source": "x_api",
        "example_data": False,
        "disclaimer": None,
        "fetched_at": fetched_at.isoformat(timespec="seconds"),
        "window": {
            "timezone": timezone_name,
            "start": window_start.isoformat(timespec="seconds"),
            "end": window_end.isoformat(timespec="seconds"),
            "api_end": api_end.astimezone(tz).isoformat(timespec="seconds"),
        },
        "users": list(found.values()),
        "posts": posts,
        "errors": errors,
        "warnings": warnings,
    }


def map_tweet(tweet: dict, username: str) -> dict | None:
    kind = classify_tweet(tweet)
    if kind is None:
        return None
    note = tweet.get("note_tweet") or {}
    text = note.get("text") or tweet.get("text") or ""
    metrics = tweet.get("public_metrics") or {}
    return {
        "id": str(tweet.get("id") or ""),
        "author_username": username,
        "created_at": tweet.get("created_at"),
        "type": kind,
        "text": text,
        "views": _metric(metrics, "impression_count"),
        "likes": _metric(metrics, "like_count"),
        "reposts": _metric(metrics, "retweet_count"),
        "replies": _metric(metrics, "reply_count"),
        "quotes": _metric(metrics, "quote_count"),
    }


def classify_tweet(tweet: dict) -> str | None:
    """original, quote, or reply. Reposts return None and are dropped.

    A post that both replies and quotes is a reply. The X API is also asked
    to exclude retweets; this classification is the rule the math trusts.
    """

    kinds = {
        str(item.get("type"))
        for item in (tweet.get("referenced_tweets") or [])
        if isinstance(item, dict)
    }
    if "retweeted" in kinds:
        return None
    if "replied_to" in kinds:
        return "reply"
    if "quoted" in kinds:
        return "quote"
    return "original"


def urllib_transport(
    url: str, headers: dict[str, str], timeout: float = 30
) -> tuple[int, dict, bytes]:
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        payload = exc.read()
        return exc.code, dict(exc.headers), payload
    except urllib.error.URLError as exc:
        raise FetchError(f"Could not reach the X API: {exc.reason}") from exc


def build_url(base: str, path: str, params: dict) -> str:
    if not path.startswith("/"):
        path = "/" + path
    pairs = [
        (key, value)
        for key, value in params.items()
        if value is not None and value != ""
    ]
    query = urllib.parse.urlencode(pairs)
    return f"{base}{path}" + (f"?{query}" if query else "")


def to_api_time(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _metric(metrics: dict, key: str):
    if key not in metrics or metrics[key] is None:
        return None
    return metrics[key]


def _bucket_for(path: str) -> str:
    if path.startswith("/users/by"):
        return "users_by"
    if re.search(r"/users/[^/]+/tweets$", path):
        return "user_tweets"
    return path


def _chunks(items: list[str], size: int) -> list[list[str]]:
    if size < 1:
        raise FetchError("batch size must be at least 1.")
    return [items[index : index + size] for index in range(0, len(items), size)]


def _optional_int(value) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def _decode_json(body: bytes) -> dict:
    try:
        loaded = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FetchError("X API returned a 200 that was not JSON.") from exc
    if not isinstance(loaded, dict):
        raise FetchError("X API returned JSON that was not an object.")
    return loaded


def _excerpt(body: bytes) -> str:
    text = body.decode("utf-8", errors="replace").strip().replace("\n", " ")
    if len(text) > 300:
        return text[:300] + "…"
    return text or "(empty)"
