"""
realtime.py
Socket.IO transport for the live notification system.

Every user who opens the site joins a private room named `user:<their id>`.
Pushing an alert is then just an emit to that room, so a notification reaches
every tab that user has open and nobody else's.

If flask-socketio is not installed the module degrades quietly: `init_realtime`
returns None, `push_to_user` becomes a no-op, and the browser falls back to
polling /api/notifications. The app still runs, alerts just arrive a few
seconds later instead of instantly.
"""
from flask import session

try:
    from flask_socketio import SocketIO, join_room

    SOCKETIO_AVAILABLE = True
except ImportError:  # pragma: no cover - depends on the local environment
    SocketIO = None
    join_room = None
    SOCKETIO_AVAILABLE = False

# Populated by init_realtime() at startup.
socketio = None


def user_room(user_id):
    """Private Socket.IO room name for one user."""
    return f"user:{user_id}"


def init_realtime(app):
    """Attach Socket.IO to the Flask app and register connection handlers."""
    global socketio

    if not SOCKETIO_AVAILABLE:
        app.logger.warning(
            "flask-socketio is not installed - notifications will use polling. "
            "Install it with: pip install flask-socketio"
        )
        return None

    # async_mode="threading" keeps this working on the plain Flask dev server,
    # with no eventlet or gevent needed.
    socketio = SocketIO(app, async_mode="threading", cors_allowed_origins="*")

    @socketio.on("connect")
    def handle_connect(auth=None):
        """Put the freshly connected socket into its owner's private room.

        Flask-SocketIO shares the signed Flask session cookie with the
        handshake, so the logged-in user is known here without the client
        sending an id it could forge.
        """
        user_id = session.get("user_id")
        if not user_id:
            return False  # reject anonymous sockets
        join_room(user_room(user_id))
        return True

    @socketio.on("ping_server")
    def handle_ping():
        return {"ok": True}

    return socketio


def push_to_user(user_id, event, payload):
    """Emit an event to one user's room. No-op when Socket.IO is unavailable."""
    if socketio is None:
        return False
    try:
        socketio.emit(event, payload, to=user_room(str(user_id)))
        return True
    except Exception:
        # A dead socket must never break the request that triggered the alert.
        return False
