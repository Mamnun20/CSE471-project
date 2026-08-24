import datetime
from collections import defaultdict

from flask import Blueprint, render_template, request, redirect, url_for, flash, session, jsonify
from models import User, Item, Review, AvailabilitySlot, ItemBooking
from modules.uploads import save_upload_file
from modules.notifications import notify, notify_admins, notify_waitlist

lender_bp = Blueprint("lender", __name__, template_folder="../templates")

VALID_CONDITIONS = ("New", "Like New", "Good", "Fair", "Worn")


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return User.objects(id=user_id).first()


def role_required(role):
    def decorator(view_func):
        from functools import wraps

        @wraps(view_func)
        def wrapped(*args, **kwargs):
            if not session.get("user_id"):
                flash("Please log in to continue.", "error")
                return redirect(url_for("login"))
            if session.get("role") != role:
                flash("You do not have access to that page.", "error")
                return redirect(url_for("dashboard_redirect"))
            return view_func(*args, **kwargs)

        return wrapped

    return decorator


def api_role_required(role):
    def decorator(view_func):
        from functools import wraps

        @wraps(view_func)
        def wrapped(*args, **kwargs):
            if not session.get("user_id"):
                return jsonify({"error": "Authentication required."}), 401
            if session.get("role") != role:
                return jsonify({"error": "You do not have permission to access this resource."}), 403
            return view_func(*args, **kwargs)

        return wrapped

    return decorator


def _parse_datetime(value):
    if value in (None, ""):
        return None
    return datetime.datetime.strptime(value, "%Y-%m-%dT%H:%M")


def _parse_iso_datetime(value):
    if value in (None, ""):
        return None

    normalized = value.strip().replace("Z", "+00:00")
    parsed = datetime.datetime.fromisoformat(normalized)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return parsed


def _to_iso(dt):
    if not dt:
        return None
    return dt.replace(microsecond=0).isoformat() + "Z"


def _add_item_stats(items):
    item_ids = [item.id for item in items]
    if not item_ids:
        return items, {}, {}

    reviews = Review.objects(item__in=item_ids).order_by("-created_at")
    now = datetime.datetime.utcnow()
    slots = AvailabilitySlot.objects(item__in=item_ids, is_booked=False, ends_at__gte=now).order_by("starts_at")

    reviews_by_item = defaultdict(list)
    slots_by_item = defaultdict(list)
    review_totals = defaultdict(lambda: {"count": 0, "sum": 0})

    for review in reviews:
        reviews_by_item[str(review.item.id)].append(review)
        review_totals[str(review.item.id)]["count"] += 1
        review_totals[str(review.item.id)]["sum"] += review.rating

    for slot in slots:
        slots_by_item[str(slot.item.id)].append(slot)

    for item in items:
        item_reviews = reviews_by_item.get(str(item.id), [])
        item_slots = slots_by_item.get(str(item.id), [])
        item.review_count = len(item_reviews)
        item.average_rating = (
            review_totals[str(item.id)]["sum"] / review_totals[str(item.id)]["count"]
            if review_totals[str(item.id)]["count"]
            else 0
        )
        item.available_slots = item_slots

    return items, reviews_by_item, slots_by_item


def _blocked_for_standing(user):
    """Suspended lenders keep read access but cannot publish anything new."""
    if user and user.standing == "Suspended":
        flash(
            "Your account is suspended, so you cannot add or change listings. "
            "Open a support ticket if you think this is a mistake.",
            "error",
        )
        return True
    return False


@lender_bp.route("/lender/dashboard", methods=["GET", "POST"])
@role_required("Lender")
def lender_dashboard():
    user = current_user()

    items = list(Item.objects(lender=user).order_by("-created_at"))
    items, reviews_by_item, slots_by_item = _add_item_stats(items)
    return render_template(
        "lender_dashboard.html",
        user=user,
        items=items,
        reviews_by_item=reviews_by_item,
        slots_by_item=slots_by_item,
    )


@lender_bp.route("/lender/listing/new", methods=["GET", "POST"])
@role_required("Lender")
def new_listing():
    user = current_user()

    if request.method == "POST":
        if _blocked_for_standing(user):
            return redirect(url_for("lender.lender_dashboard"))
        name = request.form.get("name", "").strip()
        condition = request.form.get("condition", "")
        description = request.form.get("description", "").strip()
        location = request.form.get("location", "").strip()
        media_files = request.files.getlist("media_files")
        media_raw = request.form.get("media", "").strip()
        rental_fee = request.form.get("rental_fee", "")
        available_from = request.form.get("available_from", "")
        available_to = request.form.get("available_to", "")

        if not name or condition not in VALID_CONDITIONS:
            flash("Item name and a valid condition are required.", "error")
            return redirect(url_for("lender.new_listing"))

        try:
            rental_fee_value = float(rental_fee)
            if rental_fee_value < 0:
                raise ValueError
        except (TypeError, ValueError):
            flash("Rental fee must be a valid non-negative number.", "error")
            return redirect(url_for("lender.new_listing"))

        media_list = [m.strip() for m in media_raw.split(",") if m.strip()]
        for uploaded_file in media_files:
            if uploaded_file and uploaded_file.filename:
                uploaded_path = save_upload_file(uploaded_file)
                if uploaded_path:
                    media_list.append(uploaded_path)

        item = Item(
            lender=user,
            name=name,
            condition=condition,
            description=description,
            location=location,
            media=media_list,
            rental_fee=rental_fee_value,
            is_available=True,
        )
        if available_from:
            item.available_from = datetime.datetime.strptime(available_from, "%Y-%m-%d")
        if available_to:
            item.available_to = datetime.datetime.strptime(available_to, "%Y-%m-%d")

        item.save()
        notify_admins(
            "moderation",
            "New listing awaiting review",
            f"{user.name} submitted '{item.name}'.",
            url_for("admin.listings", status="Pending"),
        )
        flash(
            "Item submitted. It will appear in renter search once an admin approves it.",
            "success",
        )
        return redirect(url_for("lender.lender_dashboard"))

    return render_template("lender_new_listing.html", user=user)


@lender_bp.route("/lender/profile", methods=["GET", "POST"])
@role_required("Lender")
def profile():
    user = current_user()

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        profile_picture = request.files.get("profile_picture")
        if not name or not phone:
            flash("Name and phone number cannot be empty.", "error")
        else:
            user.name = name
            user.phone = phone
            if profile_picture:
                uploaded_path = save_upload_file(profile_picture)
                if uploaded_path:
                    user.profile_picture = uploaded_path
            user.save()
            session["name"] = user.name
            flash("Profile updated.", "success")
        return redirect(url_for("lender.profile"))

    items = Item.objects(lender=user).order_by("-created_at")
    return render_template("lender_profile.html", user=user, items=items)


@lender_bp.route("/lender/items/<item_id>/slots", methods=["POST"])
@role_required("Lender")
#23101007
def add_item_slot(item_id):
    user = current_user()
    item = Item.objects(id=item_id, lender=user).first()
    if not item:
        flash("Item not found.", "error")
        return redirect(url_for("lender.lender_dashboard"))

    starts_at_raw = request.form.get("starts_at", "").strip()
    ends_at_raw = request.form.get("ends_at", "").strip()
    note = request.form.get("note", "").strip()

    try:
        starts_at = _parse_datetime(starts_at_raw)
        ends_at = _parse_datetime(ends_at_raw)
    except ValueError:
        flash("Please enter a valid time slot.", "error")
        return redirect(url_for("lender.lender_dashboard"))

    if not starts_at or not ends_at or ends_at <= starts_at:
        flash("The slot end time must be after the start time.", "error")
        return redirect(url_for("lender.lender_dashboard"))

    AvailabilitySlot(lender=user, item=item, starts_at=starts_at, ends_at=ends_at, note=note).save()

    # Waitlist opening: everyone who wishlisted this item hears about the
    # new window straight away.
    if item.moderation_status == "Approved" and item.is_available:
        notify_waitlist(
            item,
            f"New pickup window for '{item.name}'",
            starts_at.strftime("Opens %d %b %Y at %I:%M %p"),
        )

    flash("Availability slot added.", "success")
    return redirect(url_for("lender.lender_dashboard"))
#23101007

@lender_bp.route("/lender/slots/<slot_id>/delete", methods=["POST"])
@role_required("Lender")
#23101007
def delete_item_slot(slot_id):
    user = current_user()
    slot = AvailabilitySlot.objects(id=slot_id, lender=user).first()
    if not slot:
        flash("Availability slot not found.", "error")
        return redirect(url_for("lender.lender_dashboard"))

    slot.delete()
    flash("Availability slot removed.", "success")
    return redirect(url_for("lender.lender_dashboard"))
#23101007

@lender_bp.route("/lender/items/create", methods=["POST"])
@role_required("Lender")
def create_item():
    user = current_user()
    if _blocked_for_standing(user):
        return redirect(url_for("lender.lender_dashboard"))

    name = request.form.get("name", "").strip()
    condition = request.form.get("condition", "")
    description = request.form.get("description", "").strip()
    location = request.form.get("location", "").strip()
    media_files = request.files.getlist("media_files")
    media_raw = request.form.get("media", "").strip()
    rental_fee = request.form.get("rental_fee", "")
    available_from = request.form.get("available_from", "")
    available_to = request.form.get("available_to", "")

    if not name or condition not in VALID_CONDITIONS:
        flash("Item name and a valid condition are required.", "error")
        return redirect(url_for("lender.lender_dashboard"))

    try:
        rental_fee_value = float(rental_fee)
        if rental_fee_value < 0:
            raise ValueError
    except (TypeError, ValueError):
        flash("Rental fee must be a valid non-negative number.", "error")
        return redirect(url_for("lender.lender_dashboard"))

    media_list = [m.strip() for m in media_raw.split(",") if m.strip()]
    for uploaded_file in media_files:
        if uploaded_file and uploaded_file.filename:
            uploaded_path = save_upload_file(uploaded_file)
            if uploaded_path:
                media_list.append(uploaded_path)

    item = Item(
        lender=user,
        name=name,
        condition=condition,
        description=description,
        location=location,
        media=media_list,
        rental_fee=rental_fee_value,
        is_available=True,
    )
    if available_from:
        item.available_from = datetime.datetime.strptime(available_from, "%Y-%m-%d")
    if available_to:
        item.available_to = datetime.datetime.strptime(available_to, "%Y-%m-%d")

    item.save()
    notify_admins(
        "moderation",
        "New listing awaiting review",
        f"{user.name} submitted '{item.name}'.",
        url_for("admin.listings", status="Pending"),
    )
    flash(
        "Item submitted. It will appear in renter search once an admin approves it.",
        "success",
    )
    return redirect(url_for("lender.lender_dashboard"))


@lender_bp.route("/lender/items/<item_id>/update", methods=["POST"])
@role_required("Lender")
def update_item(item_id):
    user = current_user()
    item = Item.objects(id=item_id, lender=user).first()
    if not item:
        flash("Item not found.", "error")
        return redirect(url_for("lender.lender_dashboard"))

    name = request.form.get("name", "").strip()
    condition = request.form.get("condition", "")
    description = request.form.get("description", "").strip()
    location = request.form.get("location", "").strip()
    media_files = request.files.getlist("media_files")
    media_raw = request.form.get("media", "").strip()
    rental_fee = request.form.get("rental_fee", "")
    is_available = request.form.get("is_available") == "on"
    available_from = request.form.get("available_from", "")
    available_to = request.form.get("available_to", "")

    if not name or condition not in VALID_CONDITIONS:
        flash("Item name and a valid condition are required.", "error")
        return redirect(url_for("lender.lender_dashboard"))

    try:
        rental_fee_value = float(rental_fee)
        if rental_fee_value < 0:
            raise ValueError
    except (TypeError, ValueError):
        flash("Rental fee must be a valid non-negative number.", "error")
        return redirect(url_for("lender.lender_dashboard"))

    item.name = name
    item.condition = condition
    item.description = description
    item.location = location
    media_list = [m.strip() for m in media_raw.split(",") if m.strip()]
    for uploaded_file in media_files:
        if uploaded_file and uploaded_file.filename:
            uploaded_path = save_upload_file(uploaded_file)
            if uploaded_path:
                media_list.append(uploaded_path)
    item.media = media_list
    item.rental_fee = rental_fee_value
    item.is_available = is_available
    item.available_from = (
        datetime.datetime.strptime(available_from, "%Y-%m-%d") if available_from else None
    )
    item.available_to = (
        datetime.datetime.strptime(available_to, "%Y-%m-%d") if available_to else None
    )
    item.updated_at = datetime.datetime.utcnow()

    # Editing a listing invalidates the previous review, so it goes back into
    # the moderation queue rather than silently keeping its approved status.
    requeued = item.moderation_status != "Pending"
    if requeued:
        item.moderation_status = "Pending"
        item.moderation_note = ""
        item.reviewed_at = None
        item.reviewed_by = None

    item.save()

    if requeued:
        notify_admins(
            "moderation",
            "Edited listing awaiting review",
            f"{user.name} changed '{item.name}'.",
            url_for("admin.listings", status="Pending"),
        )
        flash("Item updated and sent back for admin review.", "success")
    else:
        flash("Item updated.", "success")
    return redirect(url_for("lender.lender_dashboard"))


@lender_bp.route("/lender/items/<item_id>/delete", methods=["POST"])
@role_required("Lender")
def delete_item(item_id):
    user = current_user()
    item = Item.objects(id=item_id, lender=user).first()
    if not item:
        flash("Item not found.", "error")
        return redirect(url_for("lender.lender_dashboard"))

    item.delete()
    flash("Item removed.", "success")
    return redirect(url_for("lender.lender_dashboard"))


@lender_bp.route("/api/lender/items/<item_id>/calendar", methods=["GET"])
@api_role_required("Lender")
def api_lender_item_calendar(item_id):
    user = current_user()
    item = Item.objects(id=item_id, lender=user).first()
    if not item:
        return jsonify({"error": "Item not found."}), 404

    slots = list(AvailabilitySlot.objects(item=item).order_by("starts_at"))
    bookings = list(ItemBooking.objects(item=item, status__in=["Pending", "Confirmed"]).order_by("starts_at"))

    events = []
    for slot in slots:
        events.append(
            {
                "id": str(slot.id),
                "event_type": "availability",
                "title": "Availability",
                "start": _to_iso(slot.starts_at),
                "end": _to_iso(slot.ends_at),
                "note": slot.note,
                "is_booked": bool(slot.is_booked),
            }
        )

    for booking in bookings:
        events.append(
            {
                "id": str(booking.id),
                "event_type": "booking",
                "title": f"Booked ({booking.status})",
                "start": _to_iso(booking.starts_at),
                "end": _to_iso(booking.ends_at),
                "status": booking.status,
                "renter_name": booking.renter.name,
            }
        )

    return jsonify(
        {
            "item": {
                "id": str(item.id),
                "name": item.name,
            },
            "events": events,
        }
    )


@lender_bp.route("/api/lender/items/<item_id>/slots", methods=["POST"])
@api_role_required("Lender")
def api_lender_add_item_slot(item_id):
    user = current_user()
    item = Item.objects(id=item_id, lender=user).first()
    if not item:
        return jsonify({"error": "Item not found."}), 404

    payload = request.get_json(silent=True) or {}
    starts_at_raw = payload.get("starts_at")
    ends_at_raw = payload.get("ends_at")
    note = str(payload.get("note", "")).strip()

    try:
        starts_at = _parse_iso_datetime(starts_at_raw)
        ends_at = _parse_iso_datetime(ends_at_raw)
    except (TypeError, ValueError):
        return jsonify({"error": "starts_at and ends_at must be valid ISO datetime strings."}), 400

    if not starts_at or not ends_at:
        return jsonify({"error": "starts_at and ends_at are required."}), 400
    if ends_at <= starts_at:
        return jsonify({"error": "The slot end time must be after the start time."}), 400

    overlaps = AvailabilitySlot.objects(
        item=item,
        starts_at__lt=ends_at,
        ends_at__gt=starts_at,
    ).first()
    if overlaps:
        return jsonify({"error": "This availability range overlaps an existing slot."}), 409

    slot = AvailabilitySlot(lender=user, item=item, starts_at=starts_at, ends_at=ends_at, note=note)
    slot.save()

    return jsonify(
        {
            "message": "Availability slot added.",
            "slot": {
                "id": str(slot.id),
                "starts_at": _to_iso(slot.starts_at),
                "ends_at": _to_iso(slot.ends_at),
                "note": slot.note,
                "is_booked": bool(slot.is_booked),
            },
        }
    ), 201
