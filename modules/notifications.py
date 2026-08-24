"""
notifications.py
Creates notifications, pushes them over Socket.IO, and exposes the JSON API
the notification bell in base.html talks to.

Every alert is written to MongoDB first and pushed second. That ordering is
deliberate: the socket is best-effort, the database is the source of truth, so
a user who was offline still sees the alert when they next load a page.
"""
import datetime

from flask import Blueprint, jsonify, request, render_template, session, redirect, url_for, flash

from models import User, Notification, WishlistItem
from modules.realtime import push_to_user

notifications_bp = Blueprint("notifications", __name__, template_folder="../templates")


# --- Creating alerts -----------------------------------------------------
def notify(user, kind, title, body="", link=""):
    """Persist one notification and push it to the user if they are online."""
    if not user:
        return None

    notification = Notification(
        user=user, kind=kind, title=title, body=body, link=link
    )
    notification.save()

    push_to_user(str(user.id), "notification", notification.to_payload())
    return notification


def notify_many(users, kind, title, body="", link=""):
    """Send the same alert to a list of users, skipping duplicates and None."""
    seen = set()
    created = []
    for user in users:
        if not user:
            continue
        key = str(user.id)
        if key in seen:
            continue
        seen.add(key)
        created.append(notify(user, kind, title, body, link))
    return created


def notify_admins(kind, title, body="", link=""):
    """Alert every administrator - used for new tickets."""
    admins = list(User.objects(role="Admin"))
    return notify_many(admins, kind, title, body, link)


def notify_waitlist(item, title, body=""):
    """Alert every renter who has this item on their wishlist.

    The wishlist doubles as a waitlist: when a booking is cancelled or a lender
    publishes a new pickup window, everyone waiting on that item hears about it.
    """
    entries = WishlistItem.objects(item=item)
    renters = []
    for entry in entries:
        try:
            renter = entry.renter
        except Exception:
            continue
        if renter and renter.in_good_standing:
            renters.append(renter)

    return notify_many(
        renters,
        "waitlist",
        title,
        body,
        link=f"/renter/items/{item.id}",
    )


# --- Helpers used by templates ------------------------------------------
def unread_count(user):
    if not user:
        return 0
    return Notification.objects(user=user, is_read=False).count()


# --- API used by the notification bell ----------------------------------
def _current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return User.objects(id=user_id).first()


def _login_required_json(view_func):
    from functools import wraps

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return jsonify({"error": "Authentication required."}), 401
        return view_func(*args, **kwargs)

    return wrapped


@notifications_bp.route("/api/notifications", methods=["GET"])
@_login_required_json
def api_list_notifications():
    """Recent alerts plus the unread badge count.

    Also the polling fallback: if Socket.IO is unavailable the browser calls
    this every few seconds instead of receiving pushes.
    """
    user = _current_user()
    if not user:
        return jsonify({"error": "Authentication required."}), 401

    limit = min(int(request.args.get("limit", 15) or 15), 50)
    notifications = list(
        Notification.objects(user=user).order_by("-created_at")[:limit]
    )

    return jsonify(
        {
            "unread": Notification.objects(user=user, is_read=False).count(),
            "count": len(notifications),
            "notifications": [n.to_payload() for n in notifications],
        }
    )


@notifications_bp.route("/api/notifications/<notification_id>/read", methods=["POST"])
@_login_required_json
def api_mark_read(notification_id):
    user = _current_user()
    notification = Notification.objects(id=notification_id, user=user).first()
    if not notification:
        return jsonify({"error": "Notification not found."}), 404

    notification.is_read = True
    notification.save()
    return jsonify({"message": "Marked as read.", "notification": notification.to_payload()})


@notifications_bp.route("/api/notifications/read-all", methods=["POST"])
@_login_required_json
def api_mark_all_read():
    user = _current_user()
    updated = Notification.objects(user=user, is_read=False).update(set__is_read=True)
    return jsonify({"message": "All notifications marked as read.", "updated": updated})


@notifications_bp.route("/notifications", methods=["GET"])
def notifications_page():
    """Full-page history, for when the dropdown is not enough."""
    if not session.get("user_id"):
        flash("Please log in to continue.", "error")
        return redirect(url_for("login"))

    user = _current_user()
    notifications = list(Notification.objects(user=user).order_by("-created_at")[:100])
    return render_template(
        "notifications.html",
        user=user,
        notifications=notifications,
        unread=Notification.objects(user=user, is_read=False).count(),
    )
