#!/usr/bin/env python3
"""Multi-User Chat Application — web UI (Flask).

Thin routes only: each handler parses and validates its HTTP input,
calls one service function from :mod:`chat`, then renders a page or
redirects. All rules (validation, membership, passwords) live in
``chat.py``; nothing about the domain is decided here.

Real-time delivery is **polling, not websockets**: the conversation
page re-fetches ``/api/messages`` every 2 seconds with ``fetch()``
and renders anything newer than the last message id it has seen.
There is no websocket server here, and the README says so honestly.

Run it with:

    pip install -r requirements.txt
    python app.py

Then open http://127.0.0.1:5000 in your browser.
Set the PORT environment variable to use a different port.
The command-line app still works exactly as before: python3 chat.py --help
"""

import os
import sys

from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import chat as svc

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-key")

APP_NAME = "Multi-User Chat Application"
APP_TAGLINE = "Real-time messaging with accounts, conversations and message history"


def current_user() -> str | None:
    """Return the logged-in username, or ``None``."""
    return session.get("username")


@app.context_processor
def inject_globals() -> dict:
    """Make the app name, tagline and current user available to templates."""
    return {"app_name": APP_NAME, "app_tagline": APP_TAGLINE,
            "current_user": current_user()}


@app.route("/")
def index() -> str:
    """Home: login/register forms, or the conversation list when
    logged in."""
    user = current_user()
    if user is None:
        return render_template("index.html", users=svc.list_users(),
                               conversations=[], stats=svc.stats())
    return render_template("index.html", users=svc.list_users(),
                           conversations=svc.list_conversations(user),
                           stats=svc.stats())


@app.route("/register", methods=["POST"])
def register() -> str:
    """Register an account and log straight in."""
    try:
        user = svc.register_user(request.form.get("username", ""),
                                 request.form.get("password", ""),
                                 request.form.get("display_name", ""))
    except svc.ChatError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))
    session["username"] = user["username"]
    flash(f"Welcome, {user['display_name']}! Your account is ready.",
          "success")
    return redirect(url_for("index"))


@app.route("/login", methods=["POST"])
def login() -> str:
    """Log in with a username and password."""
    try:
        user = svc.login_user(request.form.get("username", ""),
                              request.form.get("password", ""))
    except svc.ChatError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))
    session["username"] = user["username"]
    flash(f"Logged in as {user['display_name']}.", "success")
    return redirect(url_for("index"))


@app.route("/logout", methods=["POST"])
def logout() -> str:
    """Log out."""
    session.pop("username", None)
    flash("Logged out.", "success")
    return redirect(url_for("index"))


@app.route("/conversation/create", methods=["POST"])
def conversation_create() -> str:
    """Create a conversation with the chosen members."""
    user = current_user()
    if user is None:
        flash("Log in first to create a conversation.", "error")
        return redirect(url_for("index"))
    members = request.form.getlist("members")
    if user not in members:
        members.append(user)
    try:
        conversation = svc.create_conversation(
            request.form.get("name", ""), members)
    except svc.ChatError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))
    flash(f"Created conversation [{conversation['id']}] "
          f"{conversation['name']!r}.", "success")
    return redirect(url_for("chat_page",
                            conversation_id=conversation["id"]))


@app.route("/chat/<int:conversation_id>")
def chat_page(conversation_id: int) -> str:
    """Show one conversation and its message history.

    The page polls ``/api/messages`` for new messages; the initial
    history is rendered server-side so it works even without JS.
    """
    user = current_user()
    if user is None:
        flash("Log in first to open a conversation.", "error")
        return redirect(url_for("index"))
    try:
        messages = svc.get_messages(conversation_id)
        conversation = next(
            c for c in svc.list_conversations()
            if c["id"] == conversation_id)
    except svc.ChatError as exc:
        flash(str(exc), "error")
        return redirect(url_for("index"))
    if user.lower() not in (m.lower() for m in conversation["members"]):
        flash("You are not a member of that conversation.", "error")
        return redirect(url_for("index"))
    return render_template("chat.html", conversation=conversation,
                           messages=messages)


@app.route("/api/messages")
def api_messages() -> object:
    """Polling endpoint: return messages newer than ``after_id``.

    ``GET /api/messages?conversation_id=1&after_id=12`` returns
    ``{"messages": [...]}``. This is how the chat page gets new
    messages every 2 seconds — plain HTTP polling, no websockets.
    """
    try:
        conversation_id = int(request.args.get("conversation_id", "0"))
        after_id = int(request.args.get("after_id", "0"))
        messages = svc.get_messages(conversation_id, after_id)
    except svc.ChatError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError:
        return jsonify({"error": "conversation_id and after_id must be "
                                 "whole numbers."}), 400
    return jsonify({"messages": messages})


@app.route("/chat/<int:conversation_id>/send", methods=["POST"])
def send(conversation_id: int) -> object:
    """Send a message to a conversation.

    The chat page posts here with ``fetch()`` and expects JSON back;
    a plain form post gets a redirect instead.
    """
    user = current_user()
    if user is None:
        flash("Log in first to send a message.", "error")
        return redirect(url_for("index"))
    try:
        message = svc.send_message(conversation_id, user,
                                   request.form.get("text", ""))
    except svc.ChatError as exc:
        if request.headers.get("Accept") == "application/json":
            return jsonify({"error": str(exc)}), 400
        flash(str(exc), "error")
        return redirect(url_for("chat_page",
                                conversation_id=conversation_id))
    if request.headers.get("Accept") == "application/json":
        return jsonify(message)
    flash("Message sent.", "success")
    return redirect(url_for("chat_page", conversation_id=conversation_id))


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="127.0.0.1", port=port)
