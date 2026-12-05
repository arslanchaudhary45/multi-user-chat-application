# Multi-User Chat Application

Real-time messaging with accounts, conversations and message history. Accounts, group conversations and message history. Delivery is **polling-based, not websockets**: the chat page re-fetches new messages with `fetch()` every 2 seconds, so two users chatting in two browser windows see each other's messages live with plain Flask and no extra server. Passwords are stored as salted SHA-256 hashes, never in plain text.

## Web app

```bash
cd multi-user-chat-application
pip install -r requirements.txt
python app.py
```

Then open http://127.0.0.1:5000 in your browser. Register or log in, create conversations, and chat — the conversation page polls for new messages every 2 seconds, so a second user chatting in another window appears live. Set the `PORT` environment variable to run on a different port.

## Setup

```bash
cd multi-user-chat-application
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Requirements

- Python 3.12+
- Flask (for the web app only; see `requirements.txt`)

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The tests in `tests/` cover the service layer in `chat.py`: registration and login (including wrong-password and duplicate-username cases), conversation creation, sending, membership checks, polling with `after_id` and corrupted data files.

## Architecture

- `chat.py` — the service layer: rules, validation and storage (typed functions, `ChatError` on bad input). The `cmd_*` functions at the bottom are thin command-line wrappers around it.
- `app.py` — the Flask web UI: thin routes that validate HTTP input and call the service. No domain rules live in the routes.
- `templates/` + `static/` — the web pages and the shared design system (same layout, colors and components as the other projects).
- `chat.json` — the data file (created on first use; shipped with a small amount of clearly-marked demo data).

## Command line

```bash
cd multi-user-chat-application
python3 chat.py --help
```

## Commands

```bash
python3 chat.py register arslan hunter2 --display-name "Arslan"
```

```bash
python3 chat.py register noor secret123 --display-name "Noor"
```

```bash
python3 chat.py login arslan hunter2
```

```bash
python3 chat.py conversation-create "Arslan and Noor" arslan,noor
```

```bash
python3 chat.py send 1 arslan "Salam Noor!"
```

```bash
python3 chat.py send 1 noor "Walaikum salam!"
```

```bash
python3 chat.py read 1
```

```bash
python3 chat.py read 1 --after-id 1
```

```bash
python3 chat.py list-conversations --username arslan
```

## Data

Users, conversations and messages are saved in `chat.json` in this folder. Users store a username, display name, salt and salted SHA-256 password hash — never a plain-text password. Conversations store their member usernames; messages store the conversation id, sender, text and send time.
