#!/usr/bin/env python3
"""Multi-User Chat Application — messaging with accounts,
conversations and message history.

Architecture
------------
This module is the **service layer**: pure functions that own the data
and the rules (``load_data`` / ``save_data`` plus ``register_user``,
``login_user``, ``create_conversation``, ``send_message`` and
``get_messages``). They raise :class:`ChatError` on bad input or a
missing record instead of printing or exiting, so the command-line
app and the Flask web app (``app.py``) can both use them.

The ``cmd_*`` functions at the bottom are the thin command-line
wrappers: they turn parsed arguments into service calls and print the
results. ``app.py`` does the same for HTTP requests.

Real-time delivery is **polling, not websockets**: the web UI
re-fetches ``/api/messages`` every 2 seconds with ``fetch()`` and
renders anything newer than the last message id it has seen
(``get_messages(conversation_id, after_id=...)``). That is honest,
simple and works with plain Flask — there is no websocket server
here, and the README says so. Passwords are stored as salted
SHA-256 hashes, never in plain text.

Data is stored in ``chat.json`` next to this file.
Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import sys
from datetime import datetime

DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "chat.json")


class ChatError(ValueError):
    """Raised when a chat operation is invalid (bad input, missing record)."""


# ---------------------------------------------------------------------------
# Persistence
# ---------------------------------------------------------------------------

def empty_store() -> dict:
    """Return a fresh, empty data store."""
    return {"users": [], "conversations": [], "messages": []}


def load_data() -> dict:
    """Load the store from :data:`DATA_FILE`.

    Returns an empty store when the file does not exist yet, and also
    when it is corrupted (a warning is printed to stderr in that case).
    """
    if not os.path.exists(DATA_FILE):
        return empty_store()
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        try:
            data = json.load(f)
        except json.JSONDecodeError:
            print(f"Warning: {DATA_FILE} is corrupted; starting with an "
                  "empty store.", file=sys.stderr)
            return empty_store()
    if not isinstance(data, dict):
        return empty_store()
    store = empty_store()
    store.update({k: v for k, v in data.items() if k in store
                  and isinstance(v, list)})
    return store


def save_data(data: dict) -> None:
    """Persist ``data`` to :data:`DATA_FILE` as indented JSON."""
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Pure helpers (no I/O)
# ---------------------------------------------------------------------------

def next_id(items: list[dict]) -> int:
    """Return the next free id for a list of records."""
    return max((r["id"] for r in items), default=0) + 1


def find(items: list[dict], record_id: int) -> dict | None:
    """Return the record with ``record_id``, or ``None`` when missing."""
    for record in items:
        if record["id"] == record_id:
            return record
    return None


def find_user(data: dict, username: str) -> dict | None:
    """Return the user with ``username`` (case-insensitive), or ``None``."""
    for user in data["users"]:
        if user["username"].lower() == username.lower():
            return user
    return None


def hash_password(password: str, salt: str) -> str:
    """Return the salted SHA-256 hash of ``password`` (hex)."""
    return hashlib.sha256((salt + password).encode("utf-8")).hexdigest()


def public_user(user: dict) -> dict:
    """Return a user record without any password material."""
    return {"id": user["id"], "username": user["username"],
            "display_name": user.get("display_name") or user["username"],
            "created": user["created"]}


# ---------------------------------------------------------------------------
# Service operations
# ---------------------------------------------------------------------------

def register_user(username: str, password: str,
                  display_name: str = "") -> dict:
    """Create an account, persist it and return the public profile.

    Passwords are stored as a salted SHA-256 hash, never in plain
    text. Raises :class:`ChatError` on a blank/short username, a
    password shorter than 4 characters, or a taken username.
    """
    username = username.strip()
    if len(username) < 3 or any(ch.isspace() for ch in username):
        raise ChatError("Username must be at least 3 characters with no "
                        "spaces.")
    if len(password) < 4:
        raise ChatError("Password must be at least 4 characters.")
    data = load_data()
    if find_user(data, username) is not None:
        raise ChatError(f"Username {username!r} is already taken.")
    salt = secrets.token_hex(16)
    user = {
        "id": next_id(data["users"]),
        "username": username,
        "display_name": display_name.strip() or username,
        "salt": salt,
        "password_hash": hash_password(password, salt),
        "created": datetime.now().isoformat(timespec="seconds"),
    }
    data["users"].append(user)
    save_data(data)
    return public_user(user)


def login_user(username: str, password: str) -> dict:
    """Check a username/password pair and return the public profile.

    Raises :class:`ChatError` when the user does not exist or the
    password does not match. The two cases share one message so an
    attacker cannot tell which one failed.
    """
    data = load_data()
    user = find_user(data, username)
    if user is None or hash_password(password, user["salt"]) != \
            user["password_hash"]:
        raise ChatError("Invalid username or password.")
    return public_user(user)


def create_conversation(name: str, member_usernames: list[str]) -> dict:
    """Create a conversation with the given members and return it.

    Raises :class:`ChatError` on a blank name, fewer than two members,
    duplicate members, or a username that has no account.
    """
    name = name.strip()
    if not name:
        raise ChatError("Conversation name is required.")
    members: list[str] = []
    seen: set[str] = set()
    for raw in member_usernames:
        username = raw.strip()
        if not username:
            continue
        if username.lower() in seen:
            raise ChatError(f"Duplicate member {username!r}.")
        seen.add(username.lower())
        members.append(username)
    if len(members) < 2:
        raise ChatError("A conversation needs at least two members.")
    data = load_data()
    for username in members:
        if find_user(data, username) is None:
            raise ChatError(f"No user with username {username!r}. "
                            "They need to register first.")
    conversation = {
        "id": next_id(data["conversations"]),
        "name": name,
        "members": members,
        "created": datetime.now().isoformat(timespec="seconds"),
    }
    data["conversations"].append(conversation)
    save_data(data)
    return conversation


def send_message(conversation_id: int, sender: str, text: str) -> dict:
    """Send a message to a conversation and return it.

    Raises :class:`ChatError` on a missing conversation, a sender who
    is not a member, or blank text. Messages are capped at 2000
    characters.
    """
    text = text.strip()
    if not text:
        raise ChatError("Message text is required.")
    if len(text) > 2000:
        raise ChatError("Message is too long (maximum 2000 characters).")
    data = load_data()
    conversation = find(data["conversations"], conversation_id)
    if conversation is None:
        raise ChatError(f"No conversation with id {conversation_id}.")
    if sender.lower() not in (m.lower() for m in conversation["members"]):
        raise ChatError(f"{sender!r} is not a member of conversation "
                        f"[{conversation_id}].")
    message = {
        "id": next_id(data["messages"]),
        "conversation_id": conversation_id,
        "sender": sender,
        "text": text,
        "sent_at": datetime.now().isoformat(timespec="seconds"),
    }
    data["messages"].append(message)
    save_data(data)
    return message


def get_messages(conversation_id: int, after_id: int = 0) -> list[dict]:
    """Return a conversation's messages with ``id > after_id``, in
    sending order. This is the polling endpoint: a client passes the
    last id it has seen and gets only what is new.

    Raises :class:`ChatError` when the conversation does not exist.
    """
    data = load_data()
    if find(data["conversations"], conversation_id) is None:
        raise ChatError(f"No conversation with id {conversation_id}.")
    return [m for m in data["messages"]
            if m["conversation_id"] == conversation_id
            and m["id"] > after_id]


def list_users() -> list[dict]:
    """Return all registered users (public profiles only)."""
    return [public_user(u) for u in load_data()["users"]]


def list_conversations(username: str | None = None) -> list[dict]:
    """Return conversations (optionally only those ``username`` is a
    member of), each with its message count and last-message time,
    newest activity first."""
    data = load_data()
    rows = data["conversations"]
    if username is not None:
        rows = [c for c in rows
                if username.lower() in (m.lower() for m in c["members"])]
    out = []
    for c in rows:
        messages = [m for m in data["messages"]
                    if m["conversation_id"] == c["id"]]
        out.append({**c,
                    "message_count": len(messages),
                    "last_message_at": messages[-1]["sent_at"]
                    if messages else None})
    out.sort(key=lambda c: c["last_message_at"] or c["created"],
             reverse=True)
    return out


def stats() -> dict:
    """Return dashboard counts: users, conversations and messages."""
    data = load_data()
    return {
        "users": len(data["users"]),
        "conversations": len(data["conversations"]),
        "messages": len(data["messages"]),
    }


# ---------------------------------------------------------------------------
# Command-line wrappers (thin: arguments -> service -> printed output)
# ---------------------------------------------------------------------------

def _err(exc: ChatError) -> int:
    """Print a service error to stderr and return exit code 1."""
    print(f"Error: {exc}", file=sys.stderr)
    return 1


def cmd_register(args: argparse.Namespace) -> int:
    """Register a user from parsed CLI arguments."""
    try:
        user = register_user(args.username, args.password,
                             args.display_name)
    except ChatError as exc:
        return _err(exc)
    print(f"Registered user [{user['id']}] {user['username']}.")
    return 0


def cmd_login(args: argparse.Namespace) -> int:
    """Check a login from parsed CLI arguments."""
    try:
        user = login_user(args.username, args.password)
    except ChatError as exc:
        return _err(exc)
    print(f"Logged in as {user['username']} ({user['display_name']}).")
    return 0


def cmd_conversation_create(args: argparse.Namespace) -> int:
    """Create a conversation from parsed CLI arguments."""
    try:
        members = [m for m in args.members.split(",")]
        conversation = create_conversation(args.name, members)
    except ChatError as exc:
        return _err(exc)
    print(f"Created conversation [{conversation['id']}] "
          f"{conversation['name']!r} with members "
          f"{', '.join(conversation['members'])}.")
    return 0


def cmd_send(args: argparse.Namespace) -> int:
    """Send a message from parsed CLI arguments."""
    try:
        message = send_message(args.conversation_id, args.sender, args.text)
    except ChatError as exc:
        return _err(exc)
    print(f"Sent message [{message['id']}] to conversation "
          f"[{args.conversation_id}].")
    return 0


def cmd_read(args: argparse.Namespace) -> int:
    """Read a conversation's history from parsed CLI arguments."""
    try:
        messages = get_messages(args.conversation_id, args.after_id)
    except ChatError as exc:
        return _err(exc)
    if not messages:
        print("No messages yet.")
        return 0
    for m in messages:
        print(f"[{m['id']}] {m['sent_at']} {m['sender']}: {m['text']}")
    return 0


def cmd_list_users(args: argparse.Namespace) -> int:
    """List users from parsed CLI arguments."""
    users = list_users()
    if not users:
        print("No users yet.")
        return 0
    for u in users:
        print(f"[{u['id']}] {u['username']} ({u['display_name']}) — "
              f"joined {u['created']}")
    return 0


def cmd_list_conversations(args: argparse.Namespace) -> int:
    """List conversations from parsed CLI arguments."""
    conversations = list_conversations(args.username)
    if not conversations:
        print("No conversations found.")
        return 0
    for c in conversations:
        print(f"[{c['id']}] {c['name']} — members: "
              f"{', '.join(c['members'])} — "
              f"{c['message_count']} message(s)"
              + (f" — last message {c['last_message_at']}"
                 if c["last_message_at"] else ""))
    return 0


def cmd_stats(args: argparse.Namespace) -> int:
    """Show dashboard statistics from parsed CLI arguments."""
    s = stats()
    print(f"Users: {s['users']} | Conversations: {s['conversations']} | "
          f"Messages: {s['messages']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="chat.py",
        description="Multi-User Chat Application — accounts, "
                    "conversations and message history (polling-based).")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("register", help="Register a new user.")
    p.add_argument("username", help="Username (at least 3 characters).")
    p.add_argument("password", help="Password (at least 4 characters).")
    p.add_argument("--display-name", default="",
                   help="Display name (defaults to the username).")
    p.set_defaults(func=cmd_register)

    p = sub.add_parser("login", help="Check a username/password pair.")
    p.add_argument("username", help="Username.")
    p.add_argument("password", help="Password.")
    p.set_defaults(func=cmd_login)

    p = sub.add_parser("conversation-create",
                       help="Create a conversation.")
    p.add_argument("name", help="Conversation name.")
    p.add_argument("members",
                   help="Comma-separated member usernames, e.g. arslan,noor.")
    p.set_defaults(func=cmd_conversation_create)

    p = sub.add_parser("send", help="Send a message.")
    p.add_argument("conversation_id", type=int, help="Conversation id.")
    p.add_argument("sender", help="Sender username.")
    p.add_argument("text", help="Message text.")
    p.set_defaults(func=cmd_send)

    p = sub.add_parser("read", help="Read a conversation's messages.")
    p.add_argument("conversation_id", type=int, help="Conversation id.")
    p.add_argument("--after-id", type=int, default=0,
                   help="Only messages after this id (default: 0).")
    p.set_defaults(func=cmd_read)

    p = sub.add_parser("list-users", help="List registered users.")
    p.set_defaults(func=cmd_list_users)

    p = sub.add_parser("list-conversations", help="List conversations.")
    p.add_argument("--username", default=None,
                   help="Only conversations this user is in.")
    p.set_defaults(func=cmd_list_conversations)

    p = sub.add_parser("stats", help="Show dashboard statistics.")
    p.set_defaults(func=cmd_stats)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point for the command-line app."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
