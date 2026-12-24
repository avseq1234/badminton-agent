#!/usr/bin/env python3
"""Read-only Telegram badminton group summarizer."""

import argparse
import asyncio
import csv
import fcntl
import os
import re
import string
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import timezone
from difflib import SequenceMatcher
from typing import Iterable, List, Optional, Sequence, Tuple


DEFAULT_LIMIT = 3000
SESSION_NAME = "telegram_badminton"

COURT_RELEASE_PATTERNS = [
    r"\blet\s+go\b",
    r"\bletting\s+go\b",
    r"\brelease\b",
    r"\bgive\s+up\b",
    r"\btake\s+over\b",
    r"\bcourt\s+available\b",
]

LEVEL_ALIASES = {
    "hb": [
        r"\bhb\b",
        r"\bhigh[\s-]+beginner\b",
        r"\bhigher[\s-]+beginner\b",
    ],
    "li": [
        r"\bli\b",
        r"\bl\s*/\s*i\b",
        r"\blow[\s-]+intermediate\b",
        r"\blower[\s-]+intermediate\b",
    ],
    "mi": [
        r"\bmi\b",
        r"\bm\s*/\s*i\b",
        r"\bmid\s+intermediate\b",
        r"\bmiddle\s+intermediate\b",
        r"\bmid-int\b",
        r"\bmid\s+int\b",
        r"(?<!low )(?<!low-)(?<!lower )(?<!lower-)(?<!high )(?<!high-)(?<!higher )(?<!higher-)\bintermediate\b",
    ],
    "hi": [
        r"\bhi\b",
        r"\bh\s*/\s*i\b",
        r"\bhigh\s+intermediate\b",
        r"\bhigher\s+intermediate\b",
    ],
}


OTHER_LEVEL_PATTERNS = [
    r"\bmb[\s-]*hb\b",
    r"\bmb\b",
    r"\blb\b",
    r"\bmid[\s-]+beginner\b",
    r"\blow[\s-]+beginner\b",
    r"\bbeginners?\b",
    r"\bbeginner\s+to\s+high\s+beginner\b",
]

MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "septempber": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}

NON_DATE_FOLLOWERS = (
    r"(?!\s*(?:am|pm|hrs?|hours?|courts?|pax|slots?|players?|people|sgd|\$|/pax|pp|per|"
    r"[-–~至]\s*\d|\s+to\s+\d|:\d{2}))"
)


@dataclass(frozen=True)
class QuerySpec:
    raw_query: str
    day_marker: Optional[str]
    intent: str
    levels: Tuple[str, ...]
    terms: Tuple[str, ...]
    month: Optional[int] = None

    @property
    def level(self) -> Optional[str]:
        """Return the first requested level for backward compatibility."""
        return self.levels[0] if self.levels else None


@dataclass(frozen=True)
class MessageRecord:
    group_name: str
    sender_id: str
    sender_name: str
    date_text: str
    text: str
    link: str = ""


@dataclass(frozen=True)
class MatchResult:
    message: MessageRecord
    reason: str


def normalize_text(text: str) -> str:
    lowered = text.casefold()
    return re.sub(r"\s+", " ", lowered).strip()


def detect_month_in_query(text: str) -> Optional[int]:
    for m in re.finditer(
        r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep[a-z]*|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b",
        text,
        re.IGNORECASE,
    ):
        key = m.group(1).lower()
        if key in MONTH_MAP:
            return MONTH_MAP[key]
        if key[:3] in MONTH_MAP:
            return MONTH_MAP[key[:3]]
    return None


def parse_query(raw_query: str) -> QuerySpec:
    query = normalize_text(raw_query)
    day_match = re.search(r"(?<!\d)(\d{1,2})(?!\d)", query)
    day_marker = day_match.group(1) if day_match else None

    query_without_day = query
    if day_match:
        query_without_day = (
            query[: day_match.start()] + " " + query[day_match.end() :]
        ).strip()

    month = detect_month_in_query(query_without_day)
    levels = detect_levels(query_without_day)
    if levels:
        intent = "level_request"
    elif contains_any_pattern(query_without_day, COURT_RELEASE_PATTERNS):
        intent = "court_release"
    else:
        intent = "generic"

    terms = tuple(
        term
        for term in re.findall(r"[a-z0-9/+-]+", query_without_day)
        if term and term not in {"the", "a", "an", "on", "for", "i", "mean"}
    )
    return QuerySpec(
        raw_query=raw_query,
        day_marker=day_marker,
        intent=intent,
        levels=levels,
        terms=terms,
        month=month,
    )


def detect_level(text: str) -> Optional[str]:
    levels = detect_levels(text)
    return levels[0] if levels else None


def detect_levels(text: str) -> Tuple[str, ...]:
    matches = []
    for level, patterns in LEVEL_ALIASES.items():
        starts = [
            match.start()
            for pattern in patterns
            for match in re.finditer(pattern, text, flags=re.IGNORECASE)
        ]
        if starts:
            matches.append((min(starts), level))
    return tuple(level for _, level in sorted(matches))


def contains_any_pattern(text: str, patterns: Sequence[str]) -> bool:
    return any(re.search(pattern, text, flags=re.IGNORECASE) for pattern in patterns)


def extract_date_ranges(text: str) -> List[Tuple[int, int, str, Optional[int]]]:
    """
    Extract date markers as (start_index, end_index, day_str, month_int_or_none).
    """
    matches = []
    # 1. Day / Month (e.g. 05/09, 5/9, 5.9)
    for m in re.finditer(
        r"(?<![\d/.:-])(\d{1,2})[/.](\d{1,2})(?:[/.]\d{2,4})?(?![\d/.:-])", text
    ):
        d, mo = int(m.group(1)), int(m.group(2))
        if 1 <= d <= 31 and 1 <= mo <= 12:
            matches.append((m.start(), m.end(), str(d), mo))

    # 2. Day MonthName (e.g. 3 Sep, 3rd September)
    for m in re.finditer(
        r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?\s*(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep[a-z]*|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)(?![a-z])",
        text,
        re.IGNORECASE,
    ):
        d = int(m.group(1))
        mo = MONTH_MAP.get(m.group(2).lower()[:3])
        if 1 <= d <= 31:
            matches.append((m.start(), m.end(), str(d), mo))

    # 3. MonthName Day (e.g. Sep 3, September 3rd)
    for m in re.finditer(
        r"(?<![a-z])(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep[a-z]*|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s*(\d{1,2})(?:st|nd|rd|th)?(?!\d)"
        + NON_DATE_FOLLOWERS,
        text,
        re.IGNORECASE,
    ):
        mo = MONTH_MAP.get(m.group(1).lower()[:3])
        d = int(m.group(2))
        if 1 <= d <= 31:
            matches.append((m.start(), m.end(), str(d), mo))

    # 4. Weekday + Day (e.g. Thursday 3, Wed 2, Thu 03)
    for m in re.finditer(
        r"(?<![a-z])(?:mon(?:day)?|tue(?:s|sday)?|wed(?:nesday)?|thu(?:r|rs|rsday)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)\s*,?\s*(\d{1,2})(?:st|nd|rd|th)?(?!\d)"
        + NON_DATE_FOLLOWERS,
        text,
        re.IGNORECASE,
    ):
        d = int(m.group(1))
        if 1 <= d <= 31:
            matches.append((m.start(), m.end(), str(d), None))

    # 5. Day + Weekday (e.g. 3 Thursday, 2 Wed)
    for m in re.finditer(
        r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?\s*(?:mon(?:day)?|tue(?:s|sday)?|wed(?:nesday)?|thu(?:r|rs|rsday)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)(?![a-z])",
        text,
        re.IGNORECASE,
    ):
        d = int(m.group(1))
        if 1 <= d <= 31:
            matches.append((m.start(), m.end(), str(d), None))

    # 6. Date: Day (e.g. Date: 3, Date: 03)
    for m in re.finditer(
        r"(?<![a-z])(?:date|🗓️?|📅)\s*:?\s*(\d{1,2})(?:st|nd|rd|th)?(?!\d)"
        + NON_DATE_FOLLOWERS,
        text,
        re.IGNORECASE,
    ):
        d = int(m.group(1))
        if 1 <= d <= 31:
            matches.append((m.start(), m.end(), str(d), None))

    matches.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    deduped: List[Tuple[int, int, str, Optional[int]]] = []
    for m in matches:
        if not deduped:
            deduped.append(m)
        else:
            prev = deduped[-1]
            if m[0] < prev[1]:
                if prev[3] is None and m[3] is not None:
                    deduped[-1] = m
            else:
                deduped.append(m)

    return deduped


def has_day_marker(
    text: str, day_marker: Optional[str], month: Optional[int] = None
) -> bool:
    if not day_marker:
        return True

    target_day_str = str(int(day_marker)) if day_marker.isdigit() else day_marker
    dates = extract_date_ranges(text)
    if dates:
        for _, _, d, mo in dates:
            if d == target_day_str:
                if month is None or mo is None or mo == month:
                    return True
        return False

    return bool(re.search(r"(?<!\d)" + re.escape(day_marker) + r"(?!\d)", text))


def match_message(text: str, spec: QuerySpec) -> Optional[str]:
    normalized = normalize_text(text)
    if not has_day_marker(normalized, spec.day_marker, spec.month):
        return None

    if spec.intent == "court_release":
        if contains_any_pattern(normalized, COURT_RELEASE_PATTERNS):
            return "court release phrase"
        return None

    if spec.intent == "level_request" and spec.levels:
        if not spec.day_marker:
            matched_levels = [
                level
                for level in spec.levels
                if contains_any_pattern(normalized, LEVEL_ALIASES[level])
            ]
            if matched_levels:
                return "{} level mention".format(
                    "/".join(level.upper() for level in matched_levels)
                )
            return None

        dates = extract_date_ranges(text)
        if not dates:
            matched_levels = [
                level
                for level in spec.levels
                if contains_any_pattern(normalized, LEVEL_ALIASES[level])
            ]
            if matched_levels:
                return "{} level mention".format(
                    "/".join(level.upper() for level in matched_levels)
                )
            return None

        target_day_str = str(int(spec.day_marker))
        matching_date_indices = []
        for idx, (s, e, d, mo) in enumerate(dates):
            if d == target_day_str:
                if spec.month is None or mo is None or mo == spec.month:
                    matching_date_indices.append(idx)

        if not matching_date_indices:
            return None

        header_text = text[: dates[0][0]]
        header_levels = [
            lvl
            for lvl in spec.levels
            if contains_any_pattern(header_text, LEVEL_ALIASES[lvl])
        ]

        matched_levels_all = set()
        for idx in matching_date_indices:
            start = dates[idx][0]
            end = dates[idx + 1][0] if idx + 1 < len(dates) else len(text)
            block = text[start:end]

            block_levels = [
                lvl
                for lvl in spec.levels
                if contains_any_pattern(block, LEVEL_ALIASES[lvl])
            ]
            if block_levels:
                matched_levels_all.update(block_levels)
            else:
                has_other_level = contains_any_pattern(block, OTHER_LEVEL_PATTERNS)
                if not has_other_level and header_levels:
                    matched_levels_all.update(header_levels)

        if matched_levels_all:
            ordered = [lvl for lvl in spec.levels if lvl in matched_levels_all]
            return "{} level mention".format(
                "/".join(level.upper() for level in ordered)
            )
        return None

    if spec.terms:
        missing = [
            term for term in spec.terms if not token_or_phrase_in_text(term, normalized)
        ]
        if missing:
            return None
        return "all query terms"

    return "day marker"


def token_or_phrase_in_text(term: str, text: str) -> bool:
    if len(term) <= 3 and term.isalpha():
        return bool(re.search(r"\b" + re.escape(term) + r"\b", text))
    return term in text


def dedupe_matches(matches: Iterable[MatchResult]) -> List[MatchResult]:
    kept: List[MatchResult] = []
    for match in matches:
        if is_duplicate(match, kept):
            continue
        kept.append(match)
    return kept


def is_duplicate(candidate: MatchResult, kept: Sequence[MatchResult]) -> bool:
    candidate_key = message_similarity_key(candidate.message.text)
    candidate_numbers = tuple(re.findall(r"\d+", candidate.message.text))

    for existing in kept:
        if existing.message.sender_id != candidate.message.sender_id:
            continue
        if existing.message.group_name != candidate.message.group_name:
            continue

        existing_key = message_similarity_key(existing.message.text)
        existing_numbers = tuple(re.findall(r"\d+", existing.message.text))
        if candidate_key == existing_key:
            return True
        if candidate_numbers == existing_numbers:
            similarity = SequenceMatcher(None, candidate_key, existing_key).ratio()
            if similarity >= 0.9:
                return True
    return False


def message_similarity_key(text: str) -> str:
    normalized = normalize_text(text)
    punctuation_table = str.maketrans("", "", string.punctuation)
    without_punctuation = normalized.translate(punctuation_table)
    return re.sub(r"\s+", " ", without_punctuation).strip()


def format_results(spec: QuerySpec, results: Sequence[MatchResult], raw: bool) -> str:
    if not results:
        return "No matching messages found for {!r}.".format(spec.raw_query)

    lines = [
        "Found {} de-duplicated match{} for {!r}.".format(
            len(results), "" if len(results) == 1 else "es", spec.raw_query
        )
    ]
    if spec.day_marker:
        lines.append("Day marker: {}".format(spec.day_marker))
    lines.append("Intent: {}".format(spec.intent.replace("_", " ")))
    lines.append("")

    for index, result in enumerate(results, start=1):
        message = result.message
        lines.append(
            "{}. [{}] {} at {} ({})".format(
                index,
                message.group_name,
                message.sender_name,
                message.date_text,
                result.reason,
            )
        )
        if raw:
            lines.append(message.text)
        else:
            lines.append(shorten_message(message.text))
        lines.append("")

    return "\n".join(lines).rstrip()


def shorten_message(text: str, max_len: int = 280) -> str:
    one_line = re.sub(r"\s+", " ", text).strip()
    if len(one_line) <= max_len:
        return one_line
    return one_line[: max_len - 3].rstrip() + "..."


def load_dotenv_if_available() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv()


def read_required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise SystemExit("Missing required environment variable: {}".format(name))
    return value


def read_group_refs_from_env() -> List:
    group_refs = os.getenv("TELEGRAM_GROUPS")
    if group_refs:
        parsed_refs = parse_group_refs(group_refs)
        if parsed_refs:
            return parsed_refs
        raise SystemExit("TELEGRAM_GROUPS is set but no groups were found.")

    return [parse_group_ref(read_required_env("TELEGRAM_GROUP"))]


def parse_group_refs(value: str) -> List:
    refs: List = []
    for row in csv.reader(value.splitlines()):
        for item in row:
            stripped = item.strip()
            if stripped:
                refs.append(parse_group_ref(stripped))
    return refs


def parse_group_ref(value: str):
    stripped = value.strip()
    if re.fullmatch(r"-?\d+", stripped):
        chat_id = int(stripped)
        if chat_id < 0 and not stripped.startswith("-100"):
            return int("-100{}".format(abs(chat_id)))
        return chat_id
    return stripped


def sender_display_name(sender) -> str:
    if sender is None:
        return "Unknown sender"

    first_name = getattr(sender, "first_name", None) or ""
    last_name = getattr(sender, "last_name", None) or ""
    full_name = " ".join(part for part in [first_name, last_name] if part).strip()
    if full_name:
        return full_name

    title = getattr(sender, "title", None)
    if title:
        return title

    username = getattr(sender, "username", None)
    if username:
        return "@{}".format(username)

    sender_id = getattr(sender, "id", None)
    return "sender:{}".format(sender_id) if sender_id else "Unknown sender"


def format_message_date(message_date) -> str:
    if not message_date:
        return "unknown time"
    local_date = message_date
    if message_date.tzinfo is not None:
        local_date = message_date.astimezone()
    else:
        local_date = message_date.replace(tzinfo=timezone.utc).astimezone()
    return local_date.strftime("%Y-%m-%d %H:%M")


def message_link(message) -> str:
    """Link that opens the message in Telegram for members of the group, or "" when it has none."""
    message_id = getattr(message, "id", None)
    username = getattr(getattr(message, "chat", None), "username", None)
    chat_id = str(getattr(message, "chat_id", None) or "")
    if message_id and username:
        return "https://t.me/{}/{}".format(username, message_id)
    if message_id and chat_id.startswith("-100"):
        return "https://t.me/c/{}/{}".format(chat_id[4:], message_id)
    return ""


@contextmanager
def session_lock():
    """Wait for any other program here that is using the Telegram login: its file allows one at a time."""
    with open("{}.lock".format(SESSION_NAME), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


async def collect_matches(args) -> List[MatchResult]:
    with session_lock():
        return await read_matches(args)


async def read_matches(args) -> List[MatchResult]:
    try:
        from telethon import TelegramClient, functions
    except ImportError as exc:
        raise SystemExit(
            "Telethon is not installed. Run: python3 -m pip install -r requirements.txt"
        ) from exc

    load_dotenv_if_available()
    api_id = int(read_required_env("TELEGRAM_API_ID"))
    api_hash = read_required_env("TELEGRAM_API_HASH")
    phone = os.getenv("TELEGRAM_PHONE")
    group_refs = read_group_refs_from_env()

    spec = parse_query(args.query)
    matches: List[MatchResult] = []

    async with TelegramClient(SESSION_NAME, api_id, api_hash) as client:
        if phone:
            await client.start(phone=phone)
        else:
            await client.start()

        for group_ref in group_refs:
            entity = await resolve_group_entity(client, group_ref)
            group_name = getattr(entity, "title", None) or str(group_ref)
            async for source_name, message in iter_group_messages(
                client, functions, entity, group_name, args.limit
            ):
                await append_message_match(matches, source_name, message, spec)

    return dedupe_matches(matches)


async def append_message_match(
    matches: List[MatchResult],
    group_name: str,
    message,
    spec: QuerySpec,
) -> None:
    text = getattr(message, "message", None) or getattr(message, "raw_text", None)
    if not text:
        return

    reason = match_message(text, spec)
    if not reason:
        return

    sender = await message.get_sender()
    sender_id = str(getattr(sender, "id", None) or getattr(message, "sender_id", ""))
    matches.append(
        MatchResult(
            message=MessageRecord(
                group_name=group_name,
                sender_id=sender_id,
                sender_name=sender_display_name(sender),
                date_text=format_message_date(getattr(message, "date", None)),
                text=text,
                link=message_link(message),
            ),
            reason=reason,
        )
    )


async def iter_group_messages(client, functions, entity, group_name: str, limit: int):
    if getattr(entity, "forum", False):
        topics = await get_forum_topics(client, functions, entity)
        if topics:
            for topic in topics:
                topic_id = getattr(topic, "id", None)
                if topic_id is None:
                    continue
                topic_name = getattr(topic, "title", None) or "topic:{}".format(topic_id)
                source_name = "{} / {}".format(group_name, topic_name)
                async for message in client.iter_messages(
                    entity, limit=limit, reply_to=topic_id
                ):
                    yield source_name, message
            return

    async for message in client.iter_messages(entity, limit=limit):
        yield group_name, message


async def get_forum_topics(client, functions, entity):
    try:
        result = await client(
            functions.messages.GetForumTopicsRequest(
                peer=entity,
                offset_date=None,
                offset_id=0,
                offset_topic=0,
                limit=100,
                q="",
            )
        )
    except Exception:
        return []
    return list(getattr(result, "topics", []) or [])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Summarize badminton-related Telegram group messages."
    )
    parser.add_argument("query", help='Search query, for example "let go 19" or "mi 18".')
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help="Number of latest group messages to scan. Default: %(default)s.",
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Print full matching message text instead of shortened snippets.",
    )
    return parser


def validate_args(args) -> None:
    if args.limit <= 0:
        raise SystemExit("--limit must be greater than 0")


async def resolve_group_entity(client, group_ref):
    try:
        return await client.get_entity(group_ref)
    except ValueError:
        if not isinstance(group_ref, str):
            raise

    async for dialog in client.iter_dialogs():
        if dialog.name == group_ref:
            return dialog.entity

    raise SystemExit(
        "Could not find Telegram group {!r}. Check TELEGRAM_GROUP or TELEGRAM_GROUPS in .env.".format(
            group_ref
        )
    )


async def async_main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    validate_args(args)
    spec = parse_query(args.query)
    results = await collect_matches(args)
    print(format_results(spec, results, args.raw))
    return 0


def main() -> int:
    return asyncio.run(async_main())


if __name__ == "__main__":
    raise SystemExit(main())
