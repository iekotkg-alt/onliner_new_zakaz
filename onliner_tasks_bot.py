#!/usr/bin/env python3
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API_BASE = "https://s.onliner.by/api"
TASKS_URL = f"{API_BASE}/tasks"
SECTIONS_URL = f"{API_BASE}/sections?include=categories"

DEFAULT_POLL_SECONDS = 60
DEFAULT_PAGE_LIMIT = 50
DEFAULT_MAX_PAGES = 10
DEFAULT_STATE_FILE = "state.json"
DEFAULT_REQUEST_TIMEOUT = 20
DEFAULT_RETRY_COUNT = 3
DEFAULT_RETRY_BACKOFF = 2
USER_AGENT = "onliner-tasks-bot/1.0"


def log(message):
    print(message)


def warn(message):
    print(f"WARN: {message}", file=sys.stderr)


def die(message, code=1):
    print(f"ERROR: {message}", file=sys.stderr)
    sys.exit(code)


def load_env_file(path):
    if not path:
        return
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip("\"'")
            if key and key not in os.environ:
                os.environ[key] = value


def parse_list(value):
    if not value:
        return []
    return [item for item in re.split(r"[\s,]+", value.strip()) if item]


def fetch_json(url):
    timeout = int(os.environ.get("REQUEST_TIMEOUT", DEFAULT_REQUEST_TIMEOUT))
    retries = int(os.environ.get("RETRY_COUNT", DEFAULT_RETRY_COUNT))
    backoff = float(os.environ.get("RETRY_BACKOFF", DEFAULT_RETRY_BACKOFF))
    last_error = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.load(resp)
        except (urllib.error.URLError, ValueError, OSError) as exc:
            last_error = exc
            if attempt >= retries:
                break
            time.sleep(backoff * attempt)
    raise last_error


def fetch_sections():
    data = fetch_json(SECTIONS_URL)
    sections = data.get("sections", [])
    by_id = {}
    by_slug = {}
    for section in sections:
        section_id = section.get("id")
        slug = section.get("slug")
        if section_id is not None:
            by_id[section_id] = section
        if slug:
            by_slug[str(slug).lower()] = section_id
    return sections, by_id, by_slug


def resolve_section_ids(section_tokens, by_slug):
    section_ids = []
    for token in section_tokens:
        if token.isdigit():
            section_ids.append(int(token))
            continue
        token_lower = token.lower()
        if token_lower in by_slug:
            section_ids.append(by_slug[token_lower])
        else:
            warn(f"Unknown section token: {token}")
    return sorted(set(section_ids))


def build_tasks_url(page, limit, statuses, regions):
    params = [("page", str(page)), ("limit", str(limit))]
    for status in statuses:
        params.append(("status[]", status))
    for region in regions:
        params.append(("regions[]", str(region)))
    query = urllib.parse.urlencode(params, doseq=True)
    return f"{TASKS_URL}?{query}"


def load_state(path):
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as handle:
        try:
            return json.load(handle)
        except json.JSONDecodeError:
            warn(f"State file is invalid JSON: {path}")
            return {}


def save_state(path, state):
    tmp_path = f"{path}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=True, indent=2)
    os.replace(tmp_path, path)


def escape_html(text):
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def format_task(task, section_name):
    title = escape_html(task.get("title", "Без названия"))
    description = task.get("description", "") or ""
    description = " ".join(description.split())
    if len(description) > 240:
        description = description[:237] + "..."
    description = escape_html(description)

    price = task.get("price") or {}
    amount = price.get("amount")
    currency = price.get("currency")
    if amount and currency:
        price_text = f"{amount} {currency}"
    else:
        price_text = "Не указан"

    location = task.get("location") or {}
    location_text = location.get("formatted_locality") or location.get("town") or "Не указано"

    created_at = task.get("created_at") or "Не указано"
    url = task.get("html_url") or ""

    lines = [
        "🆕 <b>Новая задача</b>",
        f"<b>{title}</b>",
        "",
        f"📌 <b>Категория:</b> {escape_html(section_name or 'Без категории')}",
        f"📍 <b>Локация:</b> {escape_html(location_text)}",
        f"💰 <b>Бюджет:</b> {escape_html(price_text)}",
        f"🕒 <b>Создано:</b> {escape_html(created_at)}",
    ]
    if description:
        lines.extend(["", f"📝 <b>Описание:</b>", description])
    return "\n".join(lines), url


def send_message(token, chat_id, text, button_url=None):
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }
    if button_url:
        payload["reply_markup"] = json.dumps(
            {
                "inline_keyboard": [
                    [{"text": "Открыть задачу", "url": button_url}]
                ]
            },
            ensure_ascii=False,
        )
    payload = urllib.parse.urlencode(payload).encode("utf-8")
    timeout = int(os.environ.get("REQUEST_TIMEOUT", DEFAULT_REQUEST_TIMEOUT))
    req = urllib.request.Request(url, data=payload, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.load(resp)
    except (urllib.error.URLError, ValueError, OSError) as exc:
        warn(f"Telegram sendMessage failed: {exc}")
        return False
    if not data.get("ok"):
        warn(f"Telegram API error: {data}")
        return False
    return True


def get_updates(token):
    url = f"https://api.telegram.org/bot{token}/getUpdates"
    try:
        data = fetch_json(url)
    except urllib.error.URLError as exc:
        die(f"Telegram getUpdates failed: {exc}")
    return data


def iter_new_tasks(state, config):
    last_seen_id = state.get("last_seen_id")
    max_seen_id = last_seen_id or 0
    new_tasks = []

    for page in range(1, config["max_pages"] + 1):
        url = build_tasks_url(
            page,
            config["page_limit"],
            config["statuses"],
            config["regions"],
        )
        data = fetch_json(url)
        tasks = data.get("tasks", [])
        if not tasks:
            break

        for task in tasks:
            task_id = task.get("id", 0)
            if task_id > max_seen_id:
                max_seen_id = task_id
            if last_seen_id is not None and task_id <= last_seen_id:
                continue
            section = task.get("section") or {}
            section_id = section.get("id")
            if config["section_ids"] and section_id not in config["section_ids"]:
                continue
            section_name = section.get("name", "Unknown")
            new_tasks.append((task_id, task, section_name))

        if last_seen_id is not None:
            if all(task.get("id", 0) <= last_seen_id for task in tasks):
                break

        if len(tasks) < config["page_limit"]:
            break

    new_tasks.sort(key=lambda item: item[0])
    return new_tasks, max_seen_id


def run_check(state, config, token, chat_id):
    try:
        new_tasks, max_seen_id = iter_new_tasks(state, config)
    except (urllib.error.URLError, ValueError, OSError) as exc:
        warn(f"Failed to fetch tasks: {exc}")
        return

    if state.get("last_seen_id") is None and not config["send_existing"]:
        state["last_seen_id"] = max_seen_id
        save_state(config["state_file"], state)
        log("Initialized state file without sending existing tasks.")
        return

    if not new_tasks:
        if max_seen_id and state.get("last_seen_id") != max_seen_id:
            state["last_seen_id"] = max_seen_id
            save_state(config["state_file"], state)
        log("No new tasks.")
        return

    for _, task, section_name in new_tasks:
        message, button_url = format_task(task, section_name)
        if not send_message(token, chat_id, message, button_url or None):
            warn("Stopping due to Telegram send error.")
            return
        time.sleep(0.4)

    state["last_seen_id"] = max_seen_id
    save_state(config["state_file"], state)
    log(f"Sent {len(new_tasks)} new task(s).")


def build_config(args):
    poll_seconds = int(os.environ.get("POLL_SECONDS", DEFAULT_POLL_SECONDS))
    page_limit = int(os.environ.get("PAGE_LIMIT", DEFAULT_PAGE_LIMIT))
    max_pages = int(os.environ.get("MAX_PAGES", DEFAULT_MAX_PAGES))
    state_file = os.environ.get("STATE_FILE", DEFAULT_STATE_FILE)

    statuses = parse_list(os.environ.get("STATUSES", "active"))
    regions = [int(item) for item in parse_list(os.environ.get("REGIONS", "")) if item.isdigit()]
    section_tokens = parse_list(os.environ.get("SECTIONS", ""))

    sections, _, sections_by_slug = fetch_sections()
    section_ids = resolve_section_ids(section_tokens, sections_by_slug) if section_tokens else []

    config = {
        "poll_seconds": poll_seconds,
        "page_limit": page_limit,
        "max_pages": max_pages,
        "state_file": state_file,
        "statuses": statuses,
        "regions": regions,
        "section_ids": section_ids,
        "send_existing": os.environ.get("SEND_EXISTING", "0") == "1",
        "all_sections": sections,
    }
    return config


def main():
    parser = argparse.ArgumentParser(description="Onliner tasks Telegram notifier")
    parser.add_argument("--list-sections", action="store_true", help="List available sections")
    parser.add_argument("--get-updates", action="store_true", help="Print Telegram getUpdates")
    parser.add_argument("--check-once", action="store_true", help="Run a single check")
    args = parser.parse_args()

    env_file = os.environ.get("ENV_FILE", ".env")
    load_env_file(env_file)

    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    config = build_config(args)

    if args.list_sections:
        for section in config["all_sections"]:
            section_id = section.get("id")
            slug = section.get("slug")
            name = section.get("name")
            print(f"{section_id}\t{slug}\t{name}")
        return

    if args.get_updates:
        if not token:
            die("TELEGRAM_BOT_TOKEN is required for --get-updates")
        data = get_updates(token)
        print(json.dumps(data, ensure_ascii=True, indent=2))
        return

    if not token or not chat_id:
        die("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID are required")

    state = load_state(config["state_file"])
    run_check(state, config, token, chat_id)

    if args.check_once:
        return

    while True:
        time.sleep(config["poll_seconds"])
        try:
            state = load_state(config["state_file"])
            run_check(state, config, token, chat_id)
        except Exception as exc:
            warn(f"Unexpected error in main loop: {exc}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("Stopped.")
