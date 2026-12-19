import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .gate import Refusal
from .observed import ObservedError

CALLS = ("create", "list", "metrics")
VIAS = ("api", "mcp")
ENVELOPE_KEYS = {"provider", "call", "via", "tool", "read_at", "http_status", "headers", "response", "source", "note"}
FORMAT = ('{"provider": NAME, "call": "create"|"list"|"metrics", "via": "api"|"mcp", "read_at": ISO time, '
          '"http_status": NUMBER (api only), "headers": {...} (optional), "response": the body as returned}')


class EvidenceError(ObservedError):
    pass


@dataclass
class Envelope:
    path: Path
    provider: str
    call: str
    via: str
    read_at: datetime
    http_status: Optional[int]
    headers: dict
    response: object

    @property
    def ok(self) -> bool:
        return self.http_status is None or 200 <= self.http_status < 300

    def header(self, name):
        return next((v for k, v in self.headers.items() if k.lower() == name), None)


@dataclass
class Created:
    ok: bool
    post_id: Optional[str] = None
    text: Optional[str] = None
    status: Optional[str] = None
    when: Optional[datetime] = None
    code: Optional[str] = None
    message: Optional[str] = None
    error_class: Optional[str] = None
    outcome: Optional[str] = None
    retry_after: Optional[int] = None


@dataclass
class Listed:
    post_id: str
    network: Optional[str]
    text: Optional[str]
    when: Optional[datetime]
    status: str
    message: Optional[str] = None
    public_url: Optional[str] = None
    media: Optional[int] = None
    extra: dict = field(default_factory=dict)


def load(path, tz: ZoneInfo, known) -> Envelope:
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise EvidenceError([f"{path}: {exc.strerror}"])
    except json.JSONDecodeError as exc:
        raise EvidenceError([f"{path}: invalid JSON at line {exc.lineno}: {exc.msg}"])
    if not isinstance(data, dict):
        raise EvidenceError([f"{path.name}: an evidence file is an object: {FORMAT}"])
    problems = [f"{path.name}: unknown key {k}" for k in data if k not in ENVELOPE_KEYS]
    if data.get("provider") not in known:
        problems.append(f"{path.name}: provider must be one of {', '.join(known)}")
    if data.get("call") not in CALLS:
        problems.append(f"{path.name}: call must be one of {', '.join(CALLS)}")
    if data.get("via") not in VIAS:
        problems.append(f"{path.name}: via must be api or mcp")
    status = data.get("http_status")
    if data.get("via") == "api" and (not isinstance(status, int) or isinstance(status, bool) or not 100 <= status <= 599):
        problems.append(f"{path.name}: via api needs http_status, the HTTP status code of the response")
    if data.get("via") == "mcp" and status is not None:
        problems.append(f"{path.name}: http_status is for via api only")
    if "response" not in data:
        problems.append(f"{path.name}: response is missing; save the body exactly as returned")
    headers = data.get("headers") or {}
    if not isinstance(headers, dict):
        problems.append(f"{path.name}: headers must be an object")
    read_at = None
    try:
        read_at = parse_time(data.get("read_at"), tz)
    except (TypeError, ValueError):
        problems.append(f"{path.name}: read_at must be the ISO date and time the response was saved")
    if problems:
        raise EvidenceError(problems)
    return Envelope(path, data["provider"], data["call"], data["via"], read_at, status, headers, data["response"])


def parse_time(value, tz) -> datetime:
    if not isinstance(value, str):
        raise TypeError(value)
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    dt = datetime.fromisoformat(text)
    return dt if dt.tzinfo else dt.replace(tzinfo=tz)


def _bad(env, what):
    return EvidenceError([f"{env.path.name}: {what}. Nothing was recorded. If you cannot tell whether the post was "
                          "saved, record it with --result error --outcome unknown"])


def _failed_read(env):
    return Refusal(f"the {env.provider} {env.call} call failed (HTTP {env.http_status}): nothing is recorded; "
                   "call it again later")


def error_row(desc, http=None, code=None, typename=None, mcp=None):
    for row in desc["errors"]:
        if http is not None and "http" in row and (row["http"] == str(http)
                                                   or (row["http"] == "5xx" and 500 <= http <= 599)):
            return row
        if code is not None and row.get("code") == code:
            return row
        if typename is not None and row.get("typename") == typename:
            return row
        if mcp is not None and row.get("mcp") == mcp:
            return row
    return None


def _failure(desc, env, row, code, message):
    retry = env.header("retry-after")
    retry_after = int(retry) if isinstance(retry, (int, str)) and str(retry).isdigit() else None
    if row is None:
        return Created(False, code=code, message=message, error_class="unknown", outcome="unknown",
                       retry_after=retry_after)
    return Created(False, code=code, message=message, error_class=row["class"], outcome=row["outcome"],
                   retry_after=retry_after)


def _body_message(body):
    if isinstance(body, dict) and isinstance(body.get("message"), str):
        return body["message"]
    if isinstance(body, str) and body.strip():
        return body.strip()[:300]
    return None


def _text(value, env, what):
    if value is None:
        return None
    if not isinstance(value, str):
        raise _bad(env, f"{what} must be text")
    return value


def _id(value, desc, env, what):
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str) or not re.match(desc.get("id_pattern", r"^\S+$"), value):
        raise _bad(env, f"{what} {value!r} is not a {desc['name']} post id")
    return value


def parse_create(desc, env) -> Created:
    return {"postiz": _postiz_create, "buffer": _buffer_create}[desc["id"]](desc, env)


def parse_list(desc, env, tz) -> list:
    if not env.ok:
        raise _failed_read(env)
    return {"postiz": _postiz_list, "buffer": _buffer_list, "metricool": _metricool_list}[desc["id"]](desc, env, tz)


def parse_metrics(desc, env, tz) -> list:
    if not env.ok:
        raise _failed_read(env)
    return {"buffer": _buffer_metrics, "metricool": _metricool_metrics}[desc["id"]](desc, env, tz)


def _postiz_create(desc, env):
    body = env.response
    if env.via == "api" and not env.ok:
        message = f"HTTP {env.http_status} from Postiz create" + (f": {_body_message(body)}" if _body_message(body) else "")
        return _failure(desc, env, error_row(desc, http=env.http_status), f"http-{env.http_status}", message)
    if env.via == "mcp" and isinstance(body, dict) and set(body) == {"errors"}:
        return _failure(desc, env, error_row(desc, mcp="errors"), "mcp-errors", f"Postiz refused the post: {body['errors']}")
    if env.via == "mcp" and isinstance(body, dict) and set(body) == {"output"}:
        body = body["output"]
    if not isinstance(body, list) or len(body) != 1 or not isinstance(body[0], dict):
        raise _bad(env, "a Postiz create response is a list with one {postId, integration} object per channel, "
                        "and one operation is one channel")
    row = body[0]
    if not isinstance(row.get("integration"), str):
        raise _bad(env, "the create response has no integration id")
    return Created(True, post_id=_id(row.get("postId"), desc, env, "postId"))


def _postiz_list(desc, env, tz):
    body = env.response
    if not isinstance(body, dict) or not isinstance(body.get("posts"), list):
        raise _bad(env, 'a Postiz list response is {"posts": [...]}')
    posts = []
    for n, raw in enumerate(body["posts"], 1):
        if not isinstance(raw, dict):
            raise _bad(env, f"post {n} is not an object")
        state = raw.get("state")
        if state not in ("QUEUE", "PUBLISHED", "ERROR", "DRAFT"):
            raise _bad(env, f"post {n} has state {state!r}, not one of QUEUE, PUBLISHED, ERROR, DRAFT")
        integration = raw.get("integration")
        network = integration.get("providerIdentifier") if isinstance(integration, dict) else raw.get("platform")
        when = None
        if raw.get("publishDate") is not None:
            try:
                when = parse_time(raw["publishDate"], timezone.utc)
            except (TypeError, ValueError):
                raise _bad(env, f"post {n} publishDate {raw['publishDate']!r} is not an ISO time")
        release = raw.get("releaseId")
        status = "releaseId:missing" if release == "missing" else state
        posts.append(Listed(_id(raw.get("id"), desc, env, f"post {n} id"), _text(network, env, f"post {n} platform"),
                            _text(raw.get("content"), env, f"post {n} content"), when, status,
                            message=_text(raw.get("error"), env, f"post {n} error"),
                            public_url=_text(raw.get("releaseURL"), env, f"post {n} releaseURL")))
    return posts


BUFFER_STATUSES = ("draft", "needs_approval", "scheduled", "sending", "sent", "error")


def _buffer_post(desc, env, raw, label):
    if not isinstance(raw, dict):
        raise _bad(env, f"{label} is not an object")
    status = raw.get("status")
    if status not in BUFFER_STATUSES:
        raise _bad(env, f"{label} has status {status!r}, not one of {', '.join(BUFFER_STATUSES)}")
    key = status
    if status == "sent":
        mode = raw.get("schedulingType")
        if mode not in ("automatic", "notification"):
            raise _bad(env, f"{label} is sent without schedulingType automatic or notification; select schedulingType: "
                            "a sent notification post is not published")
        key = f"sent:{mode}"
    when = None
    if raw.get("dueAt") is not None:
        try:
            when = parse_time(raw["dueAt"], None)
        except (TypeError, ValueError):
            raise _bad(env, f"{label} dueAt {raw['dueAt']!r} is not an ISO time")
        if when.tzinfo is None:
            raise _bad(env, f"{label} dueAt has no UTC offset")
    error = raw.get("error")
    message = error.get("message") if isinstance(error, dict) else None
    return Listed(_id(raw.get("id"), desc, env, f"{label} id"), _text(raw.get("channelService"), env, f"{label} channelService"),
                  _text(raw.get("text"), env, f"{label} text"), when, key, message=_text(message, env, f"{label} error"),
                  public_url=_text(raw.get("externalLink"), env, f"{label} externalLink"),
                  extra={"metrics": raw.get("metrics"), "metricsUpdatedAt": raw.get("metricsUpdatedAt")})


def _buffer_create(desc, env):
    body = env.response
    if env.via == "api" and not env.ok:
        message = f"HTTP {env.http_status} from Buffer createPost"
        code = f"http-{env.http_status}"
        if isinstance(body, dict) and isinstance(body.get("errors"), list) and body["errors"]:
            first = body["errors"][0] if isinstance(body["errors"][0], dict) else {}
            message += f": {first.get('message')}" if first.get("message") else ""
        return _failure(desc, env, error_row(desc, http=env.http_status), code, message)
    if env.via == "mcp":
        post = body.get("post") if isinstance(body, dict) and set(body) == {"post"} else body
        found = _buffer_post(desc, env, post, "the saved post")
        return Created(True, post_id=found.post_id, text=found.text, status=found.status, when=found.when)
    if not isinstance(body, dict):
        raise _bad(env, "a Buffer GraphQL response is an object with data and, on failure, errors")
    errors = body.get("errors")
    result = (body.get("data") or {}).get("createPost") if isinstance(body.get("data"), dict) else None
    if result is None:
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            extensions = errors[0].get("extensions") if isinstance(errors[0].get("extensions"), dict) else {}
            code = extensions.get("code")
            return _failure(desc, env, error_row(desc, code=code), code or "graphql-error",
                            f"Buffer createPost: {errors[0].get('message')}")
        raise _bad(env, "the response has neither data.createPost nor errors")
    if not isinstance(result, dict):
        raise _bad(env, "data.createPost is not an object")
    if isinstance(result.get("post"), dict):
        found = _buffer_post(desc, env, result["post"], "data.createPost.post")
        return Created(True, post_id=found.post_id, text=found.text, status=found.status, when=found.when)
    if isinstance(result.get("message"), str):
        typename = result.get("__typename")
        return _failure(desc, env, error_row(desc, typename=typename) if typename else None,
                        typename or "MutationError", f"Buffer createPost: {result['message']}")
    raise _bad(env, "data.createPost has neither post nor message; select __typename, post and message")


def _buffer_nodes(desc, env):
    body = env.response
    if env.via == "mcp" and isinstance(body, dict) and isinstance(body.get("posts"), list):
        return body["posts"]
    if env.via == "mcp" and isinstance(body, list):
        return body
    if not isinstance(body, dict) or not isinstance(body.get("data"), dict):
        raise _bad(env, "a Buffer posts response is {data: {posts: {edges: [{node: ...}]}}}")
    if body.get("errors"):
        raise Refusal(f"the Buffer list call returned errors: nothing is recorded; call it again later")
    posts = body["data"].get("posts")
    if isinstance(posts, dict) and isinstance(posts.get("edges"), list):
        return [e.get("node") if isinstance(e, dict) else None for e in posts["edges"]]
    if isinstance(body["data"].get("post"), dict):
        return [body["data"]["post"]]
    raise _bad(env, "data.posts.edges is missing")


def _buffer_list(desc, env, tz):
    return [_buffer_post(desc, env, node, f"post {n}") for n, node in enumerate(_buffer_nodes(desc, env), 1)]


def _buffer_metrics(desc, env, tz):
    rows = []
    for n, node in enumerate(_buffer_nodes(desc, env), 1):
        if not isinstance(node, dict) or "metrics" not in node:
            raise _bad(env, f"post {n} has no metrics field; select metrics {{ type name value unit }}")
        post_id = _id(node.get("id"), desc, env, f"post {n} id")
        if node["metrics"] is None:
            rows.append({"post_id": post_id, "metric": None, "value": None,
                         "reason": "Buffer returned no metrics for this post yet"})
            continue
        if not isinstance(node["metrics"], list):
            raise _bad(env, f"post {n} metrics is not a list")
        for m in node["metrics"]:
            value = m.get("value") if isinstance(m, dict) else None
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not isinstance(m.get("type"), str):
                raise _bad(env, f"post {n} has a metric without a type and a numeric value")
            row = {"post_id": post_id, "metric": m["type"], "value": value, "unit": m.get("unit"),
                   "updated_at": node.get("metricsUpdatedAt")}
            if value == 0 and desc.get("metrics_zero") == "null":
                row["value"] = None
                row["reason"] = "Buffer reports 0 for a metric the network did not report, so 0 is not a count"
            rows.append(row)
    return rows


METRICOOL_STATUSES = ("PUBLISHED", "PUBLISHING", "PENDING", "AWAITING_CONFIRMATION", "ERROR", "DRAFT")


def _metricool_rows(env):
    body = env.response
    if isinstance(body, dict) and isinstance(body.get("data"), list):
        return body["data"]
    raise _bad(env, 'a Metricool list response is {"data": [...]}')


def _zone_time(env, value, label):
    if not isinstance(value, dict) or not isinstance(value.get("dateTime"), str):
        raise _bad(env, f"{label} must be {{dateTime, timezone}}")
    try:
        zone = ZoneInfo(value["timezone"]) if value.get("timezone") else None
        dt = datetime.fromisoformat(value["dateTime"])
    except (ValueError, ZoneInfoNotFoundError, TypeError):
        raise _bad(env, f"{label} {value!r} is not a date and time with a known time zone")
    if dt.tzinfo is None:
        if zone is None:
            raise _bad(env, f"{label} has no time zone")
        dt = dt.replace(tzinfo=zone)
    return dt


def _metricool_list(desc, env, tz):
    posts = []
    for n, raw in enumerate(_metricool_rows(env), 1):
        if not isinstance(raw, dict) or not isinstance(raw.get("providers"), list) or not raw["providers"]:
            raise _bad(env, f"post {n} has no providers list")
        when = _zone_time(env, raw.get("publicationDate"), f"post {n} publicationDate")
        media = raw.get("media")
        if media is not None and not isinstance(media, list):
            raise _bad(env, f"post {n} media is not a list")
        for p in raw["providers"]:
            status = p.get("status") if isinstance(p, dict) else None
            if status not in METRICOOL_STATUSES:
                raise _bad(env, f"post {n} has provider status {status!r}, not one of {', '.join(METRICOOL_STATUSES)}")
            if status == "PUBLISHED":
                status = "PUBLISHED:public_url" if p.get("publicUrl") else "PUBLISHED:no_public_url"
            posts.append(Listed(_id(raw.get("id"), desc, env, f"post {n} id"),
                                _text(p.get("network"), env, f"post {n} network"),
                                _text(raw.get("text"), env, f"post {n} text"), when, status,
                                message=_text(p.get("detailedStatus"), env, f"post {n} detailedStatus"),
                                public_url=_text(p.get("publicUrl"), env, f"post {n} publicUrl"),
                                media=len(media) if media is not None else None))
    return posts


METRICOOL_COUNTS = ("likes", "comments", "shares", "interactions", "engagement", "reach", "saved", "views",
                    "impressions", "impressionsTotal", "videoViews", "videoViewsTotal", "clicks", "follows", "reposts")


def _metricool_metrics(desc, env, tz):
    rows = []
    for n, raw in enumerate(_metricool_rows(env), 1):
        if not isinstance(raw, dict):
            raise _bad(env, f"row {n} is not an object")
        post_id = raw.get("postId") or raw.get("reelId")
        if not isinstance(post_id, str) or not post_id:
            raise _bad(env, f"row {n} has no postId or reelId")
        when = _zone_time(env, raw["publishedAt"], f"row {n} publishedAt") if raw.get("publishedAt") else None
        for name in METRICOOL_COUNTS:
            if name not in raw:
                continue
            value = raw[name]
            if value is not None and (not isinstance(value, (int, float)) or isinstance(value, bool)):
                raise _bad(env, f"row {n} {name} is not a number")
            row = {"post_id": post_id, "metric": name, "value": value, "url": raw.get("url"),
                   "published_at": when.isoformat() if when else None}
            if value is None:
                row["reason"] = "Metricool returned no value"
            rows.append(row)
    return rows
