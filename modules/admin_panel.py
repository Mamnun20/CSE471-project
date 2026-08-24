"""
admin_panel.py
Admin Role & Access Management.

A dedicated panel, reachable only by users whose role is "Admin", for:
  * reviewing pending item listings and approving or rejecting them,
  * answering queries and complaints raised by renters and lenders,
  * acting on those complaints by warning, suspending, or reinstating accounts.

Account standing is what connects moderation to the rest of the app: only
lenders in good standing appear in renter search, and only renters in good
standing can book. Those checks live in modules/renter_dashboard.py.
"""
import datetime
from functools import wraps

from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
    jsonify,
)

from models import User, Item, SupportTicket, TicketMessage, Notification, ItemBooking, Review
from modules.notifications import notify

admin_bp = Blueprint("admin", __name__, template_folder="../templates")

MODERATION_STATUSES = ("Pending", "Approved", "Rejected")
TICKET_STATUSES = ("Open", "In Progress", "Resolved", "Dismissed")
STANDINGS = ("Good", "Warned", "Suspended")


# --- Access control ------------------------------------------------------
def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return User.objects(id=user_id).first()


def admin_required(view_func):
    """Gate a page behind the Admin role.

    Note this checks the session role AND re-reads the user, so an account
    demoted mid-session loses access on its next request rather than keeping
    it until the cookie expires.
    """

    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))

        user = current_user()
        if not user or user.role != "Admin":
            flash("You do not have access to the admin panel.", "error")
            return redirect(url_for("dashboard_redirect"))

        return view_func(*args, **kwargs)

    return wrapped


def api_admin_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return jsonify({"error": "Authentication required."}), 401
        user = current_user()
        if not user or user.role != "Admin":
            return jsonify({"error": "Administrator access required."}), 403
        return view_func(*args, **kwargs)

    return wrapped


# --- Dashboard -----------------------------------------------------------
@admin_bp.route("/admin")
@admin_required
def dashboard():
    admin = current_user()
    now = datetime.datetime.utcnow()

    pending_items = list(
        Item.objects(moderation_status="Pending").order_by("created_at")[:5]
    )
    open_tickets = list(
        SupportTicket.objects(status__in=["Open", "In Progress"]).order_by("-created_at")[:5]
    )

    stats = {
        "pending_listings": Item.objects(moderation_status="Pending").count(),
        "approved_listings": Item.objects(moderation_status="Approved").count(),
        "rejected_listings": Item.objects(moderation_status="Rejected").count(),
        "open_tickets": SupportTicket.objects(status="Open").count(),
        "in_progress_tickets": SupportTicket.objects(status="In Progress").count(),
        "resolved_tickets": SupportTicket.objects(status="Resolved").count(),
        "total_users": User.objects(role__in=["Renter", "Lender"]).count(),
        "lenders": User.objects(role="Lender").count(),
        "renters": User.objects(role="Renter").count(),
        "restricted_users": User.objects(standing__in=["Warned", "Suspended"]).count(),
        "suspended_users": User.objects(standing="Suspended").count(),
        "bookings": ItemBooking.objects(status__ne="Cancelled").count(),
    }

    return render_template(
        "admin_dashboard.html",
        admin=admin,
        stats=stats,
        pending_items=pending_items,
        open_tickets=open_tickets,
        now=now,
    )


# --- Listing moderation --------------------------------------------------
@admin_bp.route("/admin/listings")
@admin_required
def listings():
    admin = current_user()
    status = request.args.get("status", "Pending").strip()
    if status not in MODERATION_STATUSES:
        status = "Pending"

    search = request.args.get("q", "").strip()
    query = Item.objects(moderation_status=status)
    if search:
        query = query.filter(name__icontains=search)

    # Pending oldest-first so nothing waits forever; everything else newest-first.
    order = "created_at" if status == "Pending" else "-updated_at"
    items = list(query.order_by(order)[:100])

    counts = {
        state: Item.objects(moderation_status=state).count()
        for state in MODERATION_STATUSES
    }

    return render_template(
        "admin_listings.html",
        admin=admin,
        items=items,
        status=status,
        counts=counts,
        search=search,
        statuses=MODERATION_STATUSES,
    )


@admin_bp.route("/admin/listings/<item_id>/moderate", methods=["POST"])
@admin_required
def moderate_listing(item_id):
    admin = current_user()
    item = Item.objects(id=item_id).first()
    if not item:
        flash("Listing not found.", "error")
        return redirect(url_for("admin.listings"))

    decision = request.form.get("decision", "").strip()
    note = request.form.get("note", "").strip()

    if decision not in ("Approved", "Rejected", "Pending"):
        flash("Unknown moderation decision.", "error")
        return redirect(url_for("admin.listings"))

    item.moderation_status = decision
    item.moderation_note = note
    item.reviewed_at = datetime.datetime.utcnow()
    item.reviewed_by = admin
    item.updated_at = datetime.datetime.utcnow()
    item.save()

    # Tell the lender what happened, in real time.
    if decision == "Approved":
        notify(
            item.lender,
            "moderation",
            f"'{item.name}' is now live",
            note or "Your listing passed review and renters can now find it.",
            url_for("lender.lender_dashboard"),
        )
        flash(f"Approved '{item.name}'.", "success")
    elif decision == "Rejected":
        notify(
            item.lender,
            "moderation",
            f"'{item.name}' was not approved",
            note or "An administrator rejected this listing. Edit it and resubmit.",
            url_for("lender.lender_dashboard"),
        )
        flash(f"Rejected '{item.name}'.", "success")
    else:
        flash(f"'{item.name}' moved back to the pending queue.", "success")

    return redirect(url_for("admin.listings", status=request.form.get("return_to", decision)))


@admin_bp.route("/admin/listings/bulk", methods=["POST"])
@admin_required
def bulk_moderate():
    """Approve or reject several queued listings in one action."""
    admin = current_user()
    decision = request.form.get("decision", "").strip()
    item_ids = request.form.getlist("item_ids")

    if decision not in ("Approved", "Rejected"):
        flash("Unknown moderation decision.", "error")
        return redirect(url_for("admin.listings"))
    if not item_ids:
        flash("Select at least one listing first.", "error")
        return redirect(url_for("admin.listings"))

    now = datetime.datetime.utcnow()
    handled = 0
    for item in Item.objects(id__in=item_ids):
        item.moderation_status = decision
        item.reviewed_at = now
        item.reviewed_by = admin
        item.updated_at = now
        item.save()
        handled += 1
        notify(
            item.lender,
            "moderation",
            f"'{item.name}' was {decision.lower()}",
            "Reviewed by an administrator.",
            url_for("lender.lender_dashboard"),
        )

    flash(f"{handled} listing(s) {decision.lower()}.", "success")
    return redirect(url_for("admin.listings"))


# --- Support tickets -----------------------------------------------------
@admin_bp.route("/admin/tickets")
@admin_required
def tickets():
    admin = current_user()
    status = request.args.get("status", "Open").strip()
    if status not in TICKET_STATUSES + ("All",):
        status = "Open"

    query = SupportTicket.objects() if status == "All" else SupportTicket.objects(status=status)
    ticket_list = list(query.order_by("-created_at")[:100])

    counts = {state: SupportTicket.objects(status=state).count() for state in TICKET_STATUSES}
    counts["All"] = SupportTicket.objects().count()

    return render_template(
        "admin_tickets.html",
        admin=admin,
        tickets=ticket_list,
        status=status,
        counts=counts,
        statuses=TICKET_STATUSES,
    )


@admin_bp.route("/admin/tickets/<ticket_id>", methods=["GET", "POST"])
@admin_required
def ticket_detail(ticket_id):
    admin = current_user()
    ticket = SupportTicket.objects(id=ticket_id).first()
    if not ticket:
        flash("Ticket not found.", "error")
        return redirect(url_for("admin.tickets"))

    if request.method == "POST":
        reply = request.form.get("reply", "").strip()
        new_status = request.form.get("status", "").strip()

        if reply:
            ticket.messages.append(
                TicketMessage(author=admin, author_role="Admin", body=reply)
            )
            notify(
                ticket.reporter,
                "support",
                "An admin replied to your ticket",
                ticket.subject,
                url_for("support.ticket_detail", ticket_id=ticket.id),
            )

        if new_status in TICKET_STATUSES and new_status != ticket.status:
            ticket.status = new_status
            notify(
                ticket.reporter,
                "support",
                f"Your ticket is now {new_status}",
                ticket.subject,
                url_for("support.ticket_detail", ticket_id=ticket.id),
            )

        ticket.handled_by = admin
        ticket.updated_at = datetime.datetime.utcnow()
        ticket.save()

        flash("Ticket updated.", "success")
        return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))

    # Context an admin needs to judge a complaint without leaving the page.
    subject_user = ticket.about_user
    subject_stats = None
    if subject_user:
        subject_stats = {
            "listings": Item.objects(lender=subject_user).count(),
            "bookings_as_renter": ItemBooking.objects(renter=subject_user).count(),
            "bookings_as_lender": ItemBooking.objects(lender=subject_user).count(),
            "cancelled": ItemBooking.objects(
                renter=subject_user, status="Cancelled"
            ).count(),
            "reviews_received": Review.objects(lender=subject_user).count(),
            "prior_complaints": SupportTicket.objects(
                about_user=subject_user, id__ne=ticket.id
            ).count(),
        }

    return render_template(
        "admin_ticket_detail.html",
        admin=admin,
        ticket=ticket,
        subject_user=subject_user,
        subject_stats=subject_stats,
        statuses=TICKET_STATUSES,
        standings=STANDINGS,
    )


# --- User standing -------------------------------------------------------
@admin_bp.route("/admin/users")
@admin_required
def users():
    admin = current_user()
    role = request.args.get("role", "All").strip()
    standing = request.args.get("standing", "All").strip()
    search = request.args.get("q", "").strip()

    query = User.objects(role__in=["Renter", "Lender"])
    if role in ("Renter", "Lender"):
        query = query.filter(role=role)
    if standing in STANDINGS:
        query = query.filter(standing=standing)
    if search:
        query = query.filter(name__icontains=search)

    user_list = list(query.order_by("-created_at")[:100])

    # Attach a little context per row without an N+1 storm: two grouped counts.
    listing_counts = {}
    for item in Item.objects(lender__in=[u.id for u in user_list]).only("lender"):
        try:
            key = str(item.lender.id)
        except Exception:
            continue
        listing_counts[key] = listing_counts.get(key, 0) + 1

    for user in user_list:
        user.listing_count = listing_counts.get(str(user.id), 0)

    counts = {
        "All": User.objects(role__in=["Renter", "Lender"]).count(),
        "Good": User.objects(standing="Good", role__in=["Renter", "Lender"]).count(),
        "Warned": User.objects(standing="Warned").count(),
        "Suspended": User.objects(standing="Suspended").count(),
    }

    return render_template(
        "admin_users.html",
        admin=admin,
        users=user_list,
        role=role,
        standing=standing,
        search=search,
        counts=counts,
        standings=STANDINGS,
    )


@admin_bp.route("/admin/users/<user_id>/standing", methods=["POST"])
@admin_required
def set_standing(user_id):
    """Warn, suspend, or reinstate an account.

    Suspending a lender hides every listing they own from renter search;
    suspending a renter blocks new bookings. Both are reversible.
    """
    admin = current_user()
    target = User.objects(id=user_id).first()
    if not target:
        flash("User not found.", "error")
        return redirect(url_for("admin.users"))

    if target.role == "Admin":
        flash("Administrator accounts cannot be moderated from this panel.", "error")
        return redirect(url_for("admin.users"))

    standing = request.form.get("standing", "").strip()
    note = request.form.get("note", "").strip()
    ticket_id = request.form.get("ticket_id", "").strip()

    if standing not in STANDINGS:
        flash("Unknown standing value.", "error")
        return redirect(url_for("admin.users"))

    target.standing = standing
    target.standing_note = note
    target.save()

    messages = {
        "Good": ("Your account is back in good standing", "You have full access again."),
        "Warned": ("Your account has received a warning", "Please review the platform rules."),
        "Suspended": (
            "Your account has been suspended",
            "You cannot list or book until this is lifted.",
        ),
    }
    title, default_body = messages[standing]
    notify(target, "moderation", title, note or default_body, url_for("support.my_tickets"))

    # If this came from a ticket, record the action on that ticket too.
    if ticket_id:
        ticket = SupportTicket.objects(id=ticket_id).first()
        if ticket:
            ticket.action_taken = f"{standing} - {note}" if note else standing
            ticket.handled_by = admin
            ticket.updated_at = datetime.datetime.utcnow()
            ticket.save()
            flash(f"{target.name} set to {standing}, action recorded on the ticket.", "success")
            return redirect(url_for("admin.ticket_detail", ticket_id=ticket.id))

    flash(f"{target.name} is now marked {standing}.", "success")
    return redirect(url_for("admin.users"))


# --- JSON API ------------------------------------------------------------
@admin_bp.route("/api/admin/overview", methods=["GET"])
@api_admin_required
def api_overview():
    """Machine-readable version of the dashboard counters."""
    return jsonify(
        {
            "listings": {
                state: Item.objects(moderation_status=state).count()
                for state in MODERATION_STATUSES
            },
            "tickets": {
                state: SupportTicket.objects(status=state).count()
                for state in TICKET_STATUSES
            },
            "users": {
                "total": User.objects(role__in=["Renter", "Lender"]).count(),
                "good": User.objects(standing="Good", role__in=["Renter", "Lender"]).count(),
                "warned": User.objects(standing="Warned").count(),
                "suspended": User.objects(standing="Suspended").count(),
            },
            "notifications_sent": Notification.objects().count(),
        }
    )
