from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Optional

from .timeutil import local_date, parse_local

NO_TOPIC = "(no topic)"


@dataclass(frozen=True)
class Post:
    platform: str
    account: str
    when: datetime
    topic: Optional[str]
    label: str


@dataclass(frozen=True)
class Violation:
    rule: str
    platform: str
    account: str
    start: date
    end: date
    topic: Optional[str]
    posts: tuple
    message: str


def _from_item(it) -> Post:
    return Post(it.platform, it.account, it.scheduled, it.topic, it.id)


def planned_posts(manifest) -> list:
    return [_from_item(it) for it in manifest.items if not it.is_story]


def unplanned_posts(matches, tz) -> list:
    posts = []
    for m in matches:
        o = m.observed
        if m.how != "unplanned" or o.kind == "story" or not o.scheduled:
            continue
        start = " ".join(o.caption.split())[:40] or "(no caption)"
        label = f"live {o.scheduled.astimezone(tz).strftime('%Y-%m-%dT%H:%M')} \"{start}\""
        posts.append(Post(o.platform, o.account, o.scheduled, o.topic, label))
    return posts


def combined_posts(manifest, matches) -> list:
    """Planned posts at their live time where one was matched, plus live posts the manifest does not hold."""
    live_at = {m.item.id: m.observed.scheduled for m in matches if m.item and m.observed and m.observed.scheduled}
    planned = [replace(p, when=live_at.get(p.label, p.when)) for p in planned_posts(manifest)]
    return planned + unplanned_posts(matches, manifest.timezone)


def to_log(posts) -> list:
    return [{"platform": p.platform, "account": p.account, "scheduled": p.when.isoformat(), "topic": p.topic,
             "label": p.label} for p in posts]


def from_log(rows, tz) -> list:
    return [Post(r["platform"], r["account"], parse_local(r["scheduled"], tz), r["topic"], r["label"]) for r in rows]


def _by_channel(posts):
    channels = {}
    for p in sorted(posts, key=lambda p: (p.when, p.label)):
        channels.setdefault((p.platform, p.account), []).append(p)
    return sorted(channels.items())


def _violation(rule, channel, start, end, topic, posts, text):
    labels = tuple(p.label for p in posts)
    return Violation(rule, *channel, start, end, topic, labels, f"{' '.join(channel)}: {text} ({', '.join(labels)})")


def _runs(channel, posts, limit, tz):
    run = []
    for p in posts + [None]:
        if run and p and p.topic == run[-1].topic:
            run.append(p)
            continue
        if run and run[0].topic and len(run) > limit:
            start, end = local_date(run[0].when, tz), local_date(run[-1].when, tz)
            yield _violation("max_consecutive_per_topic", channel, start, end, run[0].topic, run,
                             f"{len(run)} {run[0].topic} posts in a row from {start} to {end}, maximum {limit}")
        run = [p]


def _busy_days(channel, posts, limit, tz):
    days = {}
    for p in posts:
        days.setdefault(local_date(p.when, tz), []).append(p)
    for day, group in days.items():
        if len(group) > limit:
            yield _violation("max_posts_per_day", channel, day, day, None, group,
                             f"{len(group)} posts on {day}, maximum {limit}")


def _close_posts(channel, posts, hours, now):
    for first, second in zip(posts, posts[1:]):
        gap = (second.when - first.when).total_seconds() / 3600
        if gap < hours and (now is None or second.when > now):
            yield _violation("min_hours_between_posts", channel, first.when.date(), second.when.date(), None,
                             [first, second], f"{first.when:%Y-%m-%d %H:%M} and {second.when:%H:%M} are "
                             f"{gap * 60:.0f} min apart, minimum {hours:g} h")


def _shares(channel, posts, rule, tz):
    worst = {}
    for start in sorted({local_date(p.when, tz) for p in posts}):
        end = start + timedelta(days=rule["days"] - 1)
        window = [p for p in posts if start <= local_date(p.when, tz) <= end]
        if len(window) < rule["min_posts"]:
            continue
        for topic, count in Counter(p.topic for p in window if p.topic).items():
            share = count / len(window)
            if share > rule["share"] and share > worst.get(topic, (0,))[0]:
                worst[topic] = (share, start, end, window)
    for topic, (_, start, end, window) in sorted(worst.items()):
        group = [p for p in window if p.topic == topic]
        yield _violation("max_topic_share", channel, start, end, topic, group,
                         f"{topic} is {len(group)} of {len(window)} posts from {start} to {end}, "
                         f"maximum {rule['share']:.0%}")


def check(posts, rules, tz, now=None) -> list:
    found = []
    for channel, group in _by_channel(posts):
        if rules.max_consecutive_per_topic is not None:
            found.extend(_runs(channel, group, rules.max_consecutive_per_topic, tz))
        if channel[0] in rules.max_posts_per_day:
            found.extend(_busy_days(channel, group, rules.max_posts_per_day[channel[0]], tz))
        if channel[0] in rules.min_hours_between_posts:
            found.extend(_close_posts(channel, group, rules.min_hours_between_posts[channel[0]], now))
        if rules.max_topic_share is not None:
            found.extend(_shares(channel, group, rules.max_topic_share, tz))
    return found


def without_topic(posts, rules) -> list:
    return [p.label for p in posts if rules.uses_topics and not p.topic]


def warnings_for(item, manifest, state) -> list:
    """Rules the item breaks, counting the other live posts seen by the last applied audit."""
    others = from_log([p for posts in state.other_posts.values() for p in posts], manifest.timezone)
    found = check(planned_posts(manifest) + others, manifest.rules, manifest.timezone)
    return [v.message for v in found if item.id in v.posts]


def weekly_mix(posts, tz) -> list:
    rows = []
    for (platform, account), group in _by_channel(posts):
        weeks = {}
        for p in group:
            year, week, _ = local_date(p.when, tz).isocalendar()
            weeks.setdefault(f"{year}-W{week:02d}", Counter())[p.topic or NO_TOPIC] += 1
        for week, counts in weeks.items():
            topics = dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
            rows.append({"platform": platform, "account": account, "week": week, "topics": topics})
    return rows
