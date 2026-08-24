import datetime
import math
from collections import defaultdict

from flask import Blueprint, render_template, request, redirect, url_for, flash, session, jsonify
from mongoengine.queryset.visitor import Q

from models import User, Item, WishlistItem, Review, AvailabilitySlot, ItemBooking
from modules.uploads import save_upload_file
from modules.notifications import notify, notify_waitlist

renter_bp = Blueprint("renter", __name__, template_folder="../templates")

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



def _visible_lender_ids():
    """Ids of lenders whose listings renters are allowed to see.

    Admin moderation gate #1: a lender who has been suspended disappears from
    search entirely. Warned lenders stay visible - a warning is a caution, not
    a ban.
    """
    return [u.id for u in User.objects(role="Lender", standing__ne="Suspended").only("id")]


def _visible_items_query():
    """Base query every renter-facing item lookup starts from.

    Admin moderation gate #2: only listings an administrator has approved are
    ever returned.
    """
    return Q(is_available=True) & Q(moderation_status="Approved") & Q(
        lender__in=_visible_lender_ids()
    )


def _booking_block_reason(user, item):
    """Why this renter may not book this item, or None if they may.

    Good standing is required on both sides of the transaction.
    """
    if not user.in_good_standing:
        if user.standing == "Suspended":
            return "Your account is suspended, so you cannot make bookings."
        return (
            "Your account has a warning on it. Resolve it from the support page "
            "before booking again."
        )
    if item.moderation_status != "Approved":
        return "This listing is still awaiting admin approval."
    try:
        lender = item.lender
    except Exception:
        lender = None
    if not lender or lender.standing == "Suspended":
        return "This lender is not currently accepting bookings."
    return None


def _parse_float(value):
    if value in (None, ""):
        return None
    return float(value)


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


def _item_to_api_payload(item):
    return {
        "id": str(item.id),
        "name": item.name,
        "condition": item.condition,
        "description": item.description,
        "location": item.location,
        "rental_fee": float(item.rental_fee),
        "is_available": bool(item.is_available),
        "available_from": _to_iso(item.available_from),
        "available_to": _to_iso(item.available_to),
        "media": item.media,
        "created_at": _to_iso(item.created_at),
        "lender": {
            "id": str(item.lender.id),
            "name": item.lender.name,
            "phone": item.lender.phone,
        },
        "stats": {
            "item_average_rating": round(getattr(item, "average_rating", 0), 2),
            "item_review_count": int(getattr(item, "review_count", 0)),
            "lender_average_rating": round(getattr(item, "lender_average_rating", 0), 2),
            "lender_review_count": int(getattr(item, "lender_review_count", 0)),
        },
        "availability_slots": [
            {
                "id": str(slot.id),
                "starts_at": _to_iso(slot.starts_at),
                "ends_at": _to_iso(slot.ends_at),
                "note": slot.note,
                "is_booked": bool(slot.is_booked),
            }
            for slot in getattr(item, "available_slots", [])
        ],
    }


def _booking_to_payload(booking):
    duration_hours = (booking.ends_at - booking.starts_at).total_seconds() / 3600
    billed_days = max(1, math.ceil(duration_hours / 24))

    return {
        "id": str(booking.id),
        "item_id": str(booking.item.id),
        "item_name": booking.item.name,
        "renter_id": str(booking.renter.id),
        "lender_id": str(booking.lender.id),
        "starts_at": _to_iso(booking.starts_at),
        "ends_at": _to_iso(booking.ends_at),
        "status": booking.status,
        "note": booking.note,
        "billed_days": billed_days,
        "total_price": float(booking.total_price or 0),
        "created_at": _to_iso(booking.created_at),
        "updated_at": _to_iso(booking.updated_at),
    }


def _add_item_stats(items):
    item_ids = [item.id for item in items]
    if not item_ids:
        return items, {}, {}, {}

    reviews = Review.objects(item__in=item_ids).order_by("-created_at")
    now = datetime.datetime.utcnow()
    slots = AvailabilitySlot.objects(item__in=item_ids, is_booked=False, ends_at__gte=now).order_by("starts_at")

    reviews_by_item = defaultdict(list)
    reviews_by_lender = defaultdict(list)
    slots_by_item = defaultdict(list)

    for review in reviews:
        reviews_by_item[str(review.item.id)].append(review)
        reviews_by_lender[str(review.lender.id)].append(review)

    for slot in slots:
        slots_by_item[str(slot.item.id)].append(slot)

    lender_ratings = {}
    for lender_id, lender_reviews in reviews_by_lender.items():
        lender_ratings[lender_id] = sum(review.rating for review in lender_reviews) / len(lender_reviews)

    for item in items:
        item_reviews = reviews_by_item.get(str(item.id), [])
        item_slots = slots_by_item.get(str(item.id), [])
        lender_key = str(item.lender.id)
        item.review_count = len(item_reviews)
        item.average_rating = (
            sum(review.rating for review in item_reviews) / len(item_reviews) if item_reviews else 0
        )
        item.lender_average_rating = lender_ratings.get(lender_key, 0)
        item.lender_review_count = len(reviews_by_lender.get(lender_key, []))
        item.available_slots = item_slots

    return items, reviews_by_item, reviews_by_lender, slots_by_item

#23101007
def _filter_items_from_request():
    search_term = request.args.get("q", "").strip()
    location = request.args.get("location", "").strip()
    condition = request.args.get("condition", "").strip()
    max_price_raw = request.args.get("max_price", "").strip()
    min_rating_raw = request.args.get("min_lender_rating", "").strip()
    available_start_raw = request.args.get("available_start", "").strip()
    available_end_raw = request.args.get("available_end", "").strip()
    available_week_raw = request.args.get("available_week", "").strip()

    query = _visible_items_query()

    if search_term:
        query &= Q(name__icontains=search_term) | Q(description__icontains=search_term) | Q(location__icontains=search_term)
    if location:
        query &= Q(location__icontains=location)
    if condition in VALID_CONDITIONS:
        query &= Q(condition=condition)

    try:
        max_price = _parse_float(max_price_raw)
        if max_price is not None:
            query &= Q(rental_fee__lte=max_price)
    except (TypeError, ValueError):
        flash("Please enter a valid maximum price.", "error")

    try:
        min_rating = _parse_float(min_rating_raw)
    except (TypeError, ValueError):
        min_rating = None
        flash("Please enter a valid lender rating.", "error")

    items = list(Item.objects(query).order_by("-created_at"))
    items, _, _, _ = _add_item_stats(items)

    requested_start = None
    requested_end = None

    if available_week_raw:
        try:
            year_raw, week_raw = available_week_raw.split("-W")
            week_start = datetime.datetime.fromisocalendar(int(year_raw), int(week_raw), 1)
            requested_start = week_start
            requested_end = week_start + datetime.timedelta(days=6, hours=23, minutes=59, seconds=59)
        except (TypeError, ValueError):
            flash("Please enter a valid week filter.", "error")
            available_week_raw = ""

    if available_start_raw and not requested_start:
        try:
            requested_start = datetime.datetime.strptime(available_start_raw, "%Y-%m-%d")
        except ValueError:
            flash("Please enter a valid available start date.", "error")
            available_start_raw = ""

    if available_end_raw and not requested_end:
        try:
            requested_end = datetime.datetime.strptime(available_end_raw, "%Y-%m-%d") + datetime.timedelta(
                hours=23,
                minutes=59,
                seconds=59,
            )
        except ValueError:
            flash("Please enter a valid available end date.", "error")
            available_end_raw = ""

    if requested_start and not requested_end:
        requested_end = requested_start + datetime.timedelta(hours=23, minutes=59, seconds=59)
    if requested_end and not requested_start:
        requested_start = requested_end - datetime.timedelta(hours=23, minutes=59, seconds=59)

    if requested_start and requested_end:
        slot_query = Q(is_booked=False) & Q(starts_at__lte=requested_end) & Q(ends_at__gte=requested_start)
        matching_slot_item_ids = {str(slot.item.id) for slot in AvailabilitySlot.objects(slot_query).only("item")}
        items = [item for item in items if str(item.id) in matching_slot_item_ids]

    if min_rating is not None:
        items = [item for item in items if item.lender_average_rating >= min_rating]

    filters = {
        "q": search_term,
        "location": location,
        "condition": condition,
        "max_price": max_price_raw,
        "min_lender_rating": min_rating_raw,
        "available_start": available_start_raw,
        "available_end": available_end_raw,
        "available_week": available_week_raw,
    }
    return items, filters
#23101007

@renter_bp.route("/renter/dashboard", methods=["GET", "POST"])
@role_required("Renter")
#23101007
def renter_dashboard():
    user = current_user()

    available_items, filters = _filter_items_from_request()
    wishlist_entries = WishlistItem.objects(renter=user)
    wishlisted_item_ids = {str(entry.item.id) for entry in wishlist_entries}

    return render_template(
        "renter_dashboard.html",
        user=user,
        items=available_items,
        wishlist_entries=wishlist_entries,
        wishlisted_item_ids=wishlisted_item_ids,
        filters=filters,
        condition_options=VALID_CONDITIONS,
    )
#23101007

@renter_bp.route("/renter/items/<item_id>", methods=["GET", "POST"])
@role_required("Renter")
def item_detail(item_id):
    user = current_user()
    item = Item.objects(_visible_items_query() & Q(id=item_id)).first()
    if not item:
        flash("Item not found, or it is not approved for renting yet.", "error")
        return redirect(url_for("renter.renter_dashboard"))

    if request.method == "POST":
        rating_raw = request.form.get("rating", "").strip()
        comment = request.form.get("comment", "").strip()

        try:
            rating = int(rating_raw)
        except (TypeError, ValueError):
            rating = 0

        if rating < 1 or rating > 5:
            flash("Please choose a rating from 1 to 5.", "error")
        else:
            existing_review = Review.objects(reviewer=user, item=item).first()
            if existing_review:
                existing_review.rating = rating
                existing_review.comment = comment
                existing_review.save()
                flash("Your review has been updated.", "success")
            else:
                Review(reviewer=user, item=item, lender=item.lender, rating=rating, comment=comment).save()
                flash("Thanks for reviewing this item.", "success")
        return redirect(url_for("renter.item_detail", item_id=item.id))

    items, reviews_by_item, reviews_by_lender, slots_by_item = _add_item_stats([item])
    item = items[0]
    reviews = reviews_by_item.get(str(item.id), [])
    lender_reviews = reviews_by_lender.get(str(item.lender.id), [])
    slots = slots_by_item.get(str(item.id), [])
    wishlisted = WishlistItem.objects(renter=user, item=item).first() is not None
    existing_review = Review.objects(reviewer=user, item=item).first()
    related_items = list(
        Item.objects(_visible_items_query() & Q(lender=item.lender) & Q(id__ne=item.id))
        .order_by("-created_at")[:3]
    )
    related_items, _, _, _ = _add_item_stats(related_items)

    return render_template(
        "item_detail.html",
        user=user,
        item=item,
        reviews=reviews,
        lender_reviews=lender_reviews,
        slots=slots,
        wishlisted=wishlisted,
        existing_review=existing_review,
        related_items=related_items,
    )


@renter_bp.route("/renter/lenders/<lender_id>")
@role_required("Renter")
def lender_profile_public(lender_id):
    lender = User.objects(id=lender_id, role="Lender").first()
    if not lender:
        flash("Lender profile not found.", "error")
        return redirect(url_for("renter.renter_dashboard"))
    if lender.standing == "Suspended":
        flash("That lender is not currently active on BharaKorbo.", "error")
        return redirect(url_for("renter.renter_dashboard"))

    # Only approved listings are shown on a public profile.
    items = list(
        Item.objects(lender=lender, moderation_status="Approved").order_by("-created_at")
    )
    items, reviews_by_item, reviews_by_lender, slots_by_item = _add_item_stats(items)
    reviews = reviews_by_lender.get(str(lender.id), [])
    all_slots = []
    for item in items:
        all_slots.extend(slots_by_item.get(str(item.id), []))

    lender.review_count = len(reviews)
    lender.average_rating = sum(review.rating for review in reviews) / len(reviews) if reviews else 0

    return render_template(
        "public_lender_profile.html",
        lender=lender,
        items=items,
        reviews=reviews,
        slots=all_slots,
    )


@renter_bp.route("/renter/profile", methods=["GET", "POST"])
@role_required("Renter")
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
        return redirect(url_for("renter.profile"))

    wishlist_entries = WishlistItem.objects(renter=user)
    return render_template("renter_profile.html", user=user, wishlist_entries=wishlist_entries)


@renter_bp.route("/renter/wishlist/<item_id>/add", methods=["POST"])
@role_required("Renter")
def add_to_wishlist(item_id):
    user = current_user()
    item = Item.objects(id=item_id).first()
    if not item:
        flash("Item not found.", "error")
        return redirect(url_for("renter.renter_dashboard"))

    if not WishlistItem.objects(renter=user, item=item).first():
        WishlistItem(renter=user, item=item).save()
        flash("Added to wishlist.", "success")
    else:
        flash("Item is already in your wishlist.", "error")

    return redirect(url_for("renter.renter_dashboard"))


@renter_bp.route("/renter/wishlist/<item_id>/remove", methods=["POST"])
@role_required("Renter")
def remove_from_wishlist(item_id):
    user = current_user()
    entry = WishlistItem.objects(renter=user, item=item_id).first()
    if entry:
        entry.delete()
        flash("Removed from wishlist.", "success")
    return redirect(url_for("renter.renter_dashboard"))


@renter_bp.route("/api/renter/wishlist", methods=["GET"])
@api_role_required("Renter")
def api_renter_wishlist_details():
    user = current_user()
    wishlist_entries = list(WishlistItem.objects(renter=user).order_by("-added_at"))
    items = [entry.item for entry in wishlist_entries if entry.item is not None]
    items, _, _, _ = _add_item_stats(items)
    item_map = {str(item.id): item for item in items}

    payload = []
    for entry in wishlist_entries:
        item = item_map.get(str(entry.item.id)) if entry.item else None
        if not item:
            continue
        payload.append(
            {
                "wishlist_entry_id": str(entry.id),
                "added_at": _to_iso(entry.added_at),
                "item": _item_to_api_payload(item),
            }
        )

    return jsonify(
        {
            "renter": {
                "id": str(user.id),
                "name": user.name,
                "email": user.email,
            },
            "count": len(payload),
            "wishlist": payload,
        }
    )


@renter_bp.route("/api/items/availability", methods=["GET"])
@api_role_required("Renter")
def api_items_by_availability():
    available_start_raw = request.args.get("available_start", "").strip()
    available_end_raw = request.args.get("available_end", "").strip()
    available_week_raw = request.args.get("available_week", "").strip()

    requested_start = None
    requested_end = None

    if available_week_raw:
        try:
            year_raw, week_raw = available_week_raw.split("-W")
            week_start = datetime.datetime.fromisocalendar(int(year_raw), int(week_raw), 1)
            requested_start = week_start
            requested_end = week_start + datetime.timedelta(days=6, hours=23, minutes=59, seconds=59)
        except (TypeError, ValueError):
            return jsonify({"error": "available_week must match format YYYY-Www"}), 400

    if available_start_raw and not requested_start:
        try:
            requested_start = datetime.datetime.strptime(available_start_raw, "%Y-%m-%d")
        except ValueError:
            return jsonify({"error": "available_start must match format YYYY-MM-DD"}), 400

    if available_end_raw and not requested_end:
        try:
            requested_end = datetime.datetime.strptime(available_end_raw, "%Y-%m-%d") + datetime.timedelta(
                hours=23,
                minutes=59,
                seconds=59,
            )
        except ValueError:
            return jsonify({"error": "available_end must match format YYYY-MM-DD"}), 400

    if requested_start and not requested_end:
        requested_end = requested_start + datetime.timedelta(hours=23, minutes=59, seconds=59)
    if requested_end and not requested_start:
        requested_start = requested_end - datetime.timedelta(hours=23, minutes=59, seconds=59)

    items = list(Item.objects(_visible_items_query()).order_by("-created_at"))
    items, _, _, _ = _add_item_stats(items)

    if requested_start and requested_end:
        slot_query = Q(is_booked=False) & Q(starts_at__lte=requested_end) & Q(ends_at__gte=requested_start)
        matching_slot_item_ids = {str(slot.item.id) for slot in AvailabilitySlot.objects(slot_query).only("item")}
        items = [item for item in items if str(item.id) in matching_slot_item_ids]

    return jsonify(
        {
            "filters": {
                "available_start": available_start_raw,
                "available_end": available_end_raw,
                "available_week": available_week_raw,
            },
            "count": len(items),
            "items": [_item_to_api_payload(item) for item in items],
        }
    )


@renter_bp.route("/api/items/<item_id>/bookings/calendar", methods=["GET"])
@api_role_required("Renter")
def api_item_booking_calendar(item_id):
    item = Item.objects(id=item_id).first()
    if not item:
        return jsonify({"error": "Item not found."}), 404

    availability_slots = list(
        AvailabilitySlot.objects(item=item).order_by("starts_at")
    )
    active_bookings = list(
        ItemBooking.objects(item=item, status__in=["Pending", "Confirmed"]).order_by("starts_at")
    )

    events = []
    for slot in availability_slots:
        events.append(
            {
                "id": str(slot.id),
                "event_type": "availability",
                "title": f"Available: {item.name}",
                "start": _to_iso(slot.starts_at),
                "end": _to_iso(slot.ends_at),
                "note": slot.note,
                "is_booked": bool(slot.is_booked),
            }
        )

    for booking in active_bookings:
        events.append(
            {
                "id": str(booking.id),
                "event_type": "booking",
                "title": f"Booked ({booking.status})",
                "start": _to_iso(booking.starts_at),
                "end": _to_iso(booking.ends_at),
                "status": booking.status,
                "renter_id": str(booking.renter.id),
            }
        )

    return jsonify(
        {
            "item": {
                "id": str(item.id),
                "name": item.name,
                "is_available": bool(item.is_available),
                "rental_fee": float(item.rental_fee),
            },
            "events": events,
        }
    )


@renter_bp.route("/api/items/<item_id>/bookings", methods=["POST"])
@api_role_required("Renter")
def api_create_item_booking(item_id):
    user = current_user()
    item = Item.objects(id=item_id, is_available=True).first()
    if not item:
        return jsonify({"error": "Item not found or unavailable."}), 404

    # Admin moderation gate #3: both sides must be in good standing before
    # money and property change hands.
    block_reason = _booking_block_reason(user, item)
    if block_reason:
        return jsonify({"error": block_reason}), 403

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
        return jsonify({"error": "ends_at must be later than starts_at."}), 400
    if starts_at < datetime.datetime.utcnow():
        return jsonify({"error": "Booking must start in the future."}), 400

    matching_slot = AvailabilitySlot.objects(
        item=item,
        is_booked=False,
        starts_at__lte=starts_at,
        ends_at__gte=ends_at,
    ).first()
    if not matching_slot:
        return jsonify({"error": "Selected period is outside available slots."}), 409

    overlapping_booking = ItemBooking.objects(
        item=item,
        status__in=["Pending", "Confirmed"],
        starts_at__lt=ends_at,
        ends_at__gt=starts_at,
    ).first()
    if overlapping_booking:
        return jsonify({"error": "The selected period is already booked."}), 409

    duration_hours = (ends_at - starts_at).total_seconds() / 3600
    billed_days = max(1, math.ceil(duration_hours / 24))
    total_price = billed_days * float(item.rental_fee)

    booking = ItemBooking(
        renter=user,
        lender=item.lender,
        item=item,
        starts_at=starts_at,
        ends_at=ends_at,
        status="Confirmed",
        note=note,
        total_price=total_price,
    )
    booking.save()

    if matching_slot.starts_at == starts_at and matching_slot.ends_at == ends_at:
        matching_slot.is_booked = True
        matching_slot.save()

    # Live alert: the lender hears about the request the moment it lands.
    notify(
        item.lender,
        "booking",
        f"New booking request for '{item.name}'",
        f"{user.name} booked {starts_at.strftime('%d %b %Y %I:%M %p')} "
        f"to {ends_at.strftime('%d %b %Y %I:%M %p')} - Tk {total_price:.2f}.",
        url_for("lender.lender_dashboard"),
    )

    return jsonify({"message": "Booking confirmed.", "booking": _booking_to_payload(booking)}), 201


@renter_bp.route("/api/renter/bookings", methods=["GET"])
@api_role_required("Renter")
def api_renter_bookings():
    user = current_user()
    bookings = list(ItemBooking.objects(renter=user).order_by("-created_at"))
    return jsonify(
        {
            "renter": {
                "id": str(user.id),
                "name": user.name,
            },
            "count": len(bookings),
            "bookings": [_booking_to_payload(booking) for booking in bookings],
        }
    )


@renter_bp.route("/api/renter/bookings/<booking_id>", methods=["DELETE"])
@api_role_required("Renter")
def api_cancel_renter_booking(booking_id):
    user = current_user()
    booking = ItemBooking.objects(id=booking_id, renter=user).first()
    if not booking:
        return jsonify({"error": "Booking not found."}), 404

    if booking.status == "Cancelled":
        return jsonify({"message": "Booking is already cancelled.", "booking": _booking_to_payload(booking)})

    booking.status = "Cancelled"
    booking.updated_at = datetime.datetime.utcnow()
    booking.save()

    # Free the slot back up so somebody else can take it.
    freed_slot = AvailabilitySlot.objects(
        item=booking.item,
        is_booked=True,
        starts_at__lte=booking.starts_at,
        ends_at__gte=booking.ends_at,
    ).first()
    if freed_slot:
        freed_slot.is_booked = False
        freed_slot.save()

    notify(
        booking.lender,
        "booking",
        f"Booking cancelled for '{booking.item.name}'",
        f"{user.name} cancelled {booking.starts_at.strftime('%d %b %Y')}.",
        url_for("lender.lender_dashboard"),
    )

    # Waitlist opening: tell everyone holding this item on their wishlist.
    notify_waitlist(
        booking.item,
        f"'{booking.item.name}' just freed up",
        f"A booking for {booking.starts_at.strftime('%d %b %Y')} was cancelled.",
    )

    return jsonify({"message": "Booking cancelled.", "booking": _booking_to_payload(booking)})
