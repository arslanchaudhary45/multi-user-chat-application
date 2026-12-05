"""Unit tests for the Multi-User Chat Application service layer
(chat.py).

Run from the project folder with:

    pip install -r requirements-dev.txt
    pytest

Tests use a temporary data file (``chat.DATA_FILE`` is pointed at
``tmp_path``), so they never touch the real ``chat.json``.
"""

from __future__ import annotations

import json

import pytest

import chat


@pytest.fixture(autouse=True)
def isolated_data_file(tmp_path, monkeypatch):
    """Point the service at a fresh temporary data file per test."""
    monkeypatch.setattr(chat, "DATA_FILE", str(tmp_path / "chat.json"))


def _two_users():
    """Register arslan and noor and return their profiles."""
    arslan = chat.register_user("arslan", "hunter2", "Arslan")
    noor = chat.register_user("noor", "secret123", "Noor")
    return arslan, noor


def _conversation():
    """Create the standard two-person conversation and return it."""
    _two_users()
    return chat.create_conversation("Arslan and Noor", ["arslan", "noor"])


def test_register_user_returns_public_profile():
    """Registration returns the profile without any password material."""
    user = chat.register_user("arslan", "hunter2", "Arslan")
    assert user["id"] == 1
    assert user["username"] == "arslan"
    assert user["display_name"] == "Arslan"
    assert "password_hash" not in user
    assert "salt" not in user


def test_register_user_defaults_display_name_and_rejects_bad_input():
    """Display names default to the username; short usernames,
    short passwords and taken usernames are refused."""
    user = chat.register_user("arslan", "hunter2")
    assert user["display_name"] == "arslan"
    with pytest.raises(chat.ChatError, match="at least 3 characters"):
        chat.register_user("ab", "hunter2")
    with pytest.raises(chat.ChatError, match="no spaces"):
        chat.register_user("john doe", "hunter2")
    with pytest.raises(chat.ChatError, match="at least 4 characters"):
        chat.register_user("noor", "abc")
    with pytest.raises(chat.ChatError, match="already taken"):
        chat.register_user("Arslan", "anotherpass")


def test_passwords_are_salted_hashes_not_plain_text():
    """Stored password material is a salted hash; two users with the
    same password get different hashes."""
    chat.register_user("arslan", "samepassword")
    chat.register_user("noor", "samepassword")
    data = chat.load_data()
    first, second = data["users"]
    assert first["password_hash"] != "samepassword"
    assert first["password_hash"] != second["password_hash"]
    assert first["salt"] != second["salt"]
    assert first["password_hash"] == chat.hash_password("samepassword",
                                                        first["salt"])


def test_login_user_accepts_good_password_rejects_bad():
    """Login succeeds with the right password and fails otherwise,
    without revealing whether the username exists."""
    _two_users()
    assert chat.login_user("arslan", "hunter2")["username"] == "arslan"
    with pytest.raises(chat.ChatError, match="Invalid username or password"):
        chat.login_user("arslan", "wrongpassword")
    with pytest.raises(chat.ChatError, match="Invalid username or password"):
        chat.login_user("nobody", "whatever")


def test_create_conversation_requires_two_members_who_exist():
    """Conversations need at least two registered, distinct members."""
    _two_users()
    conversation = chat.create_conversation("Group", ["arslan", "noor"])
    assert conversation["id"] == 1
    assert conversation["members"] == ["arslan", "noor"]
    with pytest.raises(chat.ChatError, match="at least two members"):
        chat.create_conversation("Solo", ["arslan"])
    with pytest.raises(chat.ChatError, match="Duplicate member"):
        chat.create_conversation("Dup", ["arslan", "Arslan"])
    with pytest.raises(chat.ChatError, match="No user with username"):
        chat.create_conversation("Ghost", ["arslan", "ghost"])
    with pytest.raises(chat.ChatError, match="name is required"):
        chat.create_conversation("   ", ["arslan", "noor"])


def test_send_message_and_read_history():
    """Messages are stored in order with sender and timestamp."""
    _conversation()
    first = chat.send_message(1, "arslan", "Salam Noor!")
    second = chat.send_message(1, "noor", "Walaikum salam!")
    assert first["id"] == 1
    assert second["id"] == 2
    messages = chat.get_messages(1)
    assert [m["text"] for m in messages] == ["Salam Noor!",
                                             "Walaikum salam!"]
    assert messages[0]["sender"] == "arslan"


def test_send_message_rejects_non_members_blank_and_long():
    """Only members can post; blank and over-long messages fail."""
    _conversation()
    with pytest.raises(chat.ChatError, match="not a member"):
        chat.send_message(1, "outsider", "Hello")
    with pytest.raises(chat.ChatError, match="Message text"):
        chat.send_message(1, "arslan", "   ")
    with pytest.raises(chat.ChatError, match="too long"):
        chat.send_message(1, "arslan", "x" * 2001)
    with pytest.raises(chat.ChatError, match="No conversation"):
        chat.send_message(9, "arslan", "Hello")


def test_polling_with_after_id_returns_only_new_messages():
    """get_messages(after_id=...) is the polling primitive: it returns
    only messages newer than the id the client has already seen."""
    _conversation()
    chat.send_message(1, "arslan", "One")
    chat.send_message(1, "noor", "Two")
    chat.send_message(1, "arslan", "Three")
    assert [m["id"] for m in chat.get_messages(1, after_id=0)] == [1, 2, 3]
    assert [m["id"] for m in chat.get_messages(1, after_id=1)] == [2, 3]
    assert chat.get_messages(1, after_id=3) == []
    with pytest.raises(chat.ChatError, match="No conversation"):
        chat.get_messages(9)


def test_two_users_chatting_end_to_end():
    """Two users can exchange messages in one conversation and each
    sees the other's messages when polling."""
    conversation = _conversation()
    chat.send_message(conversation["id"], "arslan", "Salam Noor!")
    chat.send_message(conversation["id"], "noor", "Walaikum salam!")
    chat.send_message(conversation["id"], "arslan", "How are you?")
    # Noor polls after seeing message 1 and gets the rest.
    new_for_noor = chat.get_messages(conversation["id"], after_id=1)
    assert [m["sender"] for m in new_for_noor] == ["noor", "arslan"]
    # Arslan polls after seeing message 2 and gets the last one.
    new_for_arslan = chat.get_messages(conversation["id"], after_id=2)
    assert [m["text"] for m in new_for_arslan] == ["How are you?"]


def test_list_conversations_filters_by_user_and_counts():
    """Conversation listings filter by membership and count messages."""
    _two_users()
    chat.register_user("sara", "pass1234")
    chat.create_conversation("Arslan and Noor", ["arslan", "noor"])
    chat.create_conversation("Arslan and Sara", ["arslan", "sara"])
    chat.send_message(1, "arslan", "Hi Noor")
    mine = chat.list_conversations("noor")
    assert [c["id"] for c in mine] == [1]
    assert mine[0]["message_count"] == 1
    assert mine[0]["last_message_at"] is not None
    assert len(chat.list_conversations("sara")) == 1
    assert len(chat.list_conversations()) == 2
    assert [u["username"] for u in chat.list_users()] == \
        ["arslan", "noor", "sara"]


def test_stats_counts():
    """Stats count users, conversations and messages."""
    _conversation()
    chat.send_message(1, "arslan", "Hi")
    assert chat.stats() == {"users": 2, "conversations": 1, "messages": 1}


def test_load_data_survives_corrupted_file(tmp_path, monkeypatch):
    """A corrupted chat.json starts empty instead of crashing."""
    bad_file = tmp_path / "chat.json"
    bad_file.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(chat, "DATA_FILE", str(bad_file))
    assert chat.load_data() == chat.empty_store()
    assert chat.list_users() == []


def test_save_and_load_round_trip():
    """Saved users load back exactly (public profiles only)."""
    chat.register_user("roundtrip", "password123")
    stored = json.loads(open(chat.DATA_FILE, encoding="utf-8").read())
    assert stored["users"][0]["username"] == "roundtrip"
    assert chat.list_users()[0]["username"] == "roundtrip"
