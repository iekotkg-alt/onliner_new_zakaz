Onliner Tasks Telegram Notifier

This script polls https://s.onliner.by/tasks and sends new tasks to a Telegram chat.
It uses the public API and filters by section ids or slugs.

Quick start
1) Create a bot with @BotFather and copy the token.
2) Send any message to your bot in Telegram.
3) Create a local .env file from config.example.env.
4) Get your chat id:
   python3 onliner_tasks_bot.py --get-updates
5) List sections and pick ids/slugs:
   python3 onliner_tasks_bot.py --list-sections
6) Run the bot:
   python3 onliner_tasks_bot.py

Environment
- TELEGRAM_BOT_TOKEN: Bot token (required)
- TELEGRAM_CHAT_ID: Chat id (required)
- SECTIONS: Comma or space separated section ids or slugs (optional)
- STATUSES: Task statuses, default is active
- REGIONS: Optional region ids
- POLL_SECONDS: Polling interval, default 60
- PAGE_LIMIT: Tasks per page, default 50
- MAX_PAGES: Max pages to scan per poll, default 10
- STATE_FILE: Path to state file, default state.json
- SEND_EXISTING: Set to 1 to send existing tasks on first run

Notes
- The script stores the last seen task id in STATE_FILE.
- If SECTIONS is empty, it sends all sections.
- If you want to run it in the background, use your process manager of choice.
# onliner_new_zakaz
