"""
support.py
The renter/lender half of Admin Role & Access Management: raising queries and
complaints, and following the thread once an admin replies.

Admins answer these in modules/admin_panel.py.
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
)

from models import User, Item, SupportTicket, TicketMessage
from modules.notifications import notify, notify_admins

support_bp = Blueprint("support", __name__, template_folder="../templates")

CATEGORIES = ("Query", "Complaint", "Report a user", "Report a listing")


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return User.objects(id=user_id).first()


def login_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)

    return wrapped


@support_bp.route("/support", methods=["GET", "POST"])
@login_required
def my_tickets():
    """List the user's own tickets and let them open a new one."""
    user = current_user()

    if request.method == "POST":
        subject = request.form.get("subject", "").strip()
        category = request.form.get("category", "Query").strip()
        body = request.form.get("body", "").strip()
        about_item_id = request.form.get("about_item_id", "").strip()

        errors = []
        if not subject:
            errors.append("Please give your ticket a subject.")
        if not body:
            errors.append("Please describe the issue.")
        if category not in CATEGORIES:
            errors.append("Please choose a valid category.")

        if errors:
            for err in errors:
                flash(err, "error")
            return redirect(url_for("support.my_tickets"))

        ticket = SupportTicket(
            reporter=user,
            subject=subject,
            category=category,
            status="Open",
        )

        # Optional: attach the listing (and its lender) the complaint is about.
        if about_item_id:
            item = Item.objects(id=about_item_id).first()
            if item:
                ticket.about_item = item
                if category in ("Complaint", "Report a listing", "Report a user"):
                    ticket.about_user = item.lender

        ticket.messages.append(
            TicketMessage(author=user, author_role=user.role, body=body)
        )
        ticket.save()

        notify_admins(
            "support",
            f"New {category.lower()}: {subject}",
            f"Raised by {user.name} ({user.role}).",
            url_for("admin.ticket_detail", ticket_id=ticket.id),
        )

        flash("Your ticket has been submitted. An admin will respond here.", "success")
        return redirect(url_for("support.ticket_detail", ticket_id=ticket.id))

    tickets = list(SupportTicket.objects(reporter=user).order_by("-created_at")[:50])

    # Items the user can attach: their own listings if a lender, or anything
    # they have booked or wishlisted if a renter.
    if user.role == "Lender":
        attachable = list(Item.objects(lender=user).only("name").order_by("-created_at")[:50])
    else:
        from models import ItemBooking, WishlistItem

        seen = {}
        for booking in ItemBooking.objects(renter=user).order_by("-created_at")[:50]:
            try:
                seen[str(booking.item.id)] = booking.item
            except Exception:
                continue
        for entry in WishlistItem.objects(renter=user)[:50]:
            try:
                seen[str(entry.item.id)] = entry.item
            except Exception:
                continue
        attachable = list(seen.values())

    return render_template(
        "support.html",
        user=user,
        tickets=tickets,
        categories=CATEGORIES,
        attachable=attachable,
    )


@support_bp.route("/support/<ticket_id>", methods=["GET", "POST"])
@login_required
def ticket_detail(ticket_id):
    """One conversation thread. Only the reporter (or an admin) can open it."""
    user = current_user()
    ticket = SupportTicket.objects(id=ticket_id).first()

    if not ticket:
        flash("Ticket not found.", "error")
        return redirect(url_for("support.my_tickets"))

    # Ownership check in the same style as the item routes.
    if str(ticket.reporter.id) != str(user.id) and user.role != "Admin":
        flash("You do not have access to that ticket.", "error")
        return redirect(url_for("support.my_tickets"))

    if request.method == "POST":
        body = request.form.get("body", "").strip()
        if not body:
            flash("Write a message before sending.", "error")
            return redirect(url_for("support.ticket_detail", ticket_id=ticket.id))

        ticket.messages.append(
            TicketMessage(author=user, author_role=user.role, body=body)
        )
        if ticket.status in ("Resolved", "Dismissed"):
            ticket.status = "Open"  # a reply reopens a closed ticket
        ticket.updated_at = datetime.datetime.utcnow()
        ticket.save()

        notify_admins(
            "support",
            f"Reply on: {ticket.subject}",
            f"{user.name} added a message.",
            url_for("admin.ticket_detail", ticket_id=ticket.id),
        )

        flash("Message sent.", "success")
        return redirect(url_for("support.ticket_detail", ticket_id=ticket.id))

    return render_template("support_ticket.html", user=user, ticket=ticket)
