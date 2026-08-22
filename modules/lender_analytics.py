"""
lender_analytics.py
Lender Analytics: earnings, lending volume, per-item performance and a
composite trust score for the logged-in Lender.

Routes are attached to the existing `lender_bp` blueprint, so no changes to
app.py are needed - just make sure this module is imported in
modules/__init__.py.
"""
import datetime
import math
from collections import defaultdict

from flask import render_template, jsonify

from models import Item, Review, AvailabilitySlot, ItemBooking
from modules.lender_dashboard import lender_bp, current_user, role_required, api_role_required

# --- Trust score configuration -------------------------------------------
# A brand-new lender should not sit at 0/100, and a lender with a single
# 5-star review should not outrank one with forty 4.8-star reviews. Ratings
# are therefore pulled toward a neutral prior until enough reviews exist.
RATING_PRIOR = 3.8            # assumed rating before any reviews arrive
RATING_PRIOR_WEIGHT = 3.0     # how many "virtual" reviews the prior is worth
EXPERIENCE_TARGET = 10        # completed rentals needed for full experience marks
NEUTRAL_RELIABILITY = 0.70    # reliability assumed before any booking history

WEIGHT_RATING = 40
WEIGHT_RELIABILITY = 25
WEIGHT_EXPERIENCE = 20
WEIGHT_READINESS = 15


def _safe_ref(document, field):
    """Return a referenced document, or None if the reference is dangling."""
    try:
        return getattr(document, field)
    except Exception:
        return None


def _month_key(dt):
    return dt.year * 100 + dt.month


def _month_label(year, month):
    return datetime.date(year, month, 1).strftime("%b %Y")


def _grade(score):
    if score >= 85:
        return "Highly trusted", "Renters see a strong track record on your profile."
    if score >= 70:
        return "Trusted", "Solid history. A few more completed rentals will push this higher."
    if score >= 55:
        return "Building trust", "You are on your way. Keep slots open and finish bookings."
    return "New lender", "Complete a few rentals and collect reviews to raise this."


def build_lender_analytics(user, now=None):
    """Compute every analytics figure for one lender and return a plain dict."""
    now = now or datetime.datetime.utcnow()

    items = list(Item.objects(lender=user).order_by("-created_at"))
    bookings = list(ItemBooking.objects(lender=user).order_by("-starts_at"))
    reviews = list(Review.objects(lender=user).order_by("-created_at"))
    open_slots = AvailabilitySlot.objects(
        lender=user, is_booked=False, ends_at__gte=now
    )

    # --- Booking buckets --------------------------------------------------
    cancelled = [b for b in bookings if b.status == "Cancelled"]
    active = [b for b in bookings if b.status != "Cancelled"]

    completed = [b for b in active if b.ends_at and b.ends_at <= now]
    ongoing = [b for b in active if b.starts_at <= now < b.ends_at]
    upcoming = [b for b in active if b.starts_at > now]

    earned = sum(float(b.total_price or 0) for b in completed)
    scheduled = sum(float(b.total_price or 0) for b in ongoing + upcoming)
    lost_to_cancellations = sum(float(b.total_price or 0) for b in cancelled)

    # --- Lending volume ---------------------------------------------------
    lent_item_ids = set()
    renter_ids = set()
    repeat_renter_ids = set()
    renter_counts = defaultdict(int)

    for booking in active:
        item = _safe_ref(booking, "item")
        renter = _safe_ref(booking, "renter")
        if item:
            lent_item_ids.add(str(item.id))
        if renter:
            renter_ids.add(str(renter.id))
            renter_counts[str(renter.id)] += 1

    repeat_renter_ids = {rid for rid, count in renter_counts.items() if count > 1}

    rental_days = 0
    for booking in completed:
        hours = (booking.ends_at - booking.starts_at).total_seconds() / 3600
        rental_days += max(1, math.ceil(hours / 24))

    # --- Ratings ----------------------------------------------------------
    rating_sum = sum(r.rating for r in reviews)
    rating_count = len(reviews)
    average_rating = (rating_sum / rating_count) if rating_count else 0.0
    rating_spread = {star: 0 for star in range(1, 6)}
    for review in reviews:
        rating_spread[review.rating] = rating_spread.get(review.rating, 0) + 1

    # --- Per-item performance --------------------------------------------
    per_item = {}
    for item in items:
        per_item[str(item.id)] = {
            "id": str(item.id),
            "name": item.name,
            "condition": item.condition,
            "rental_fee": float(item.rental_fee or 0),
            "is_available": bool(item.is_available),
            "times_lent": 0,
            "earned": 0.0,
            "scheduled": 0.0,
            "review_count": 0,
            "average_rating": 0.0,
            "last_lent_at": None,
        }

    for booking in active:
        item = _safe_ref(booking, "item")
        row = per_item.get(str(item.id)) if item else None
        if not row:
            continue
        row["times_lent"] += 1
        if booking.ends_at <= now:
            row["earned"] += float(booking.total_price or 0)
            if not row["last_lent_at"] or booking.ends_at > row["last_lent_at"]:
                row["last_lent_at"] = booking.ends_at
        else:
            row["scheduled"] += float(booking.total_price or 0)

    item_rating_totals = defaultdict(lambda: {"count": 0, "sum": 0})
    for review in reviews:
        item = _safe_ref(review, "item")
        if not item:
            continue
        totals = item_rating_totals[str(item.id)]
        totals["count"] += 1
        totals["sum"] += review.rating

    for item_id, totals in item_rating_totals.items():
        row = per_item.get(item_id)
        if row and totals["count"]:
            row["review_count"] = totals["count"]
            row["average_rating"] = totals["sum"] / totals["count"]

    item_rows = sorted(
        per_item.values(),
        key=lambda row: (row["earned"], row["times_lent"]),
        reverse=True,
    )
    idle_items = [row for row in item_rows if row["times_lent"] == 0]

    # --- Earnings over the last 6 months ---------------------------------
    months = []
    cursor = datetime.date(now.year, now.month, 1)
    for _ in range(6):
        months.append((cursor.year, cursor.month))
        cursor = (cursor - datetime.timedelta(days=1)).replace(day=1)
    months.reverse()

    monthly_totals = defaultdict(float)
    monthly_counts = defaultdict(int)
    for booking in completed:
        key = _month_key(booking.ends_at)
        monthly_totals[key] += float(booking.total_price or 0)
        monthly_counts[key] += 1

    monthly = []
    for year, month in months:
        key = year * 100 + month
        monthly.append(
            {
                "label": _month_label(year, month),
                "short_label": datetime.date(year, month, 1).strftime("%b"),
                "earned": round(monthly_totals[key], 2),
                "rentals": monthly_counts[key],
            }
        )
    peak_month_earning = max([row["earned"] for row in monthly] or [0])

    # --- Trust score ------------------------------------------------------
    adjusted_rating = (rating_sum + RATING_PRIOR * RATING_PRIOR_WEIGHT) / (
        rating_count + RATING_PRIOR_WEIGHT
    )
    rating_points = (adjusted_rating / 5.0) * WEIGHT_RATING

    if bookings:
        reliability_ratio = len(active) / len(bookings)
    else:
        reliability_ratio = NEUTRAL_RELIABILITY
    reliability_points = reliability_ratio * WEIGHT_RELIABILITY

    experience_ratio = min(1.0, len(completed) / EXPERIENCE_TARGET)
    experience_points = experience_ratio * WEIGHT_EXPERIENCE

    items_with_open_slots = set()
    for slot in open_slots:
        slot_item = _safe_ref(slot, "item")
        if slot_item:
            items_with_open_slots.add(str(slot_item.id))

    bookable_items = [
        item for item in items
        if item.is_available and str(item.id) in items_with_open_slots
    ]
    listing_health = (len(bookable_items) / len(items)) if items else 0.0
    profile_complete = 1.0 if (user.profile_picture and user.phone) else 0.5
    readiness_ratio = (0.7 * listing_health) + (0.3 * profile_complete)
    readiness_points = readiness_ratio * WEIGHT_READINESS

    trust_score = round(
        rating_points + reliability_points + experience_points + readiness_points
    )
    trust_score = max(0, min(100, trust_score))
    grade, grade_hint = _grade(trust_score)

    breakdown = [
        {
            "label": "Renter ratings",
            "points": round(rating_points, 1),
            "max": WEIGHT_RATING,
            "detail": (
                f"{average_rating:.1f}/5 from {rating_count} review"
                f"{'' if rating_count == 1 else 's'}"
                if rating_count else "No reviews yet, scored against a neutral baseline"
            ),
        },
        {
            "label": "Booking reliability",
            "points": round(reliability_points, 1),
            "max": WEIGHT_RELIABILITY,
            "detail": (
                f"{len(active)} of {len(bookings)} bookings kept, {len(cancelled)} cancelled"
                if bookings else "No bookings yet, scored against a neutral baseline"
            ),
        },
        {
            "label": "Lending experience",
            "points": round(experience_points, 1),
            "max": WEIGHT_EXPERIENCE,
            "detail": f"{len(completed)} of {EXPERIENCE_TARGET} completed rentals counted",
        },
        {
            "label": "Listing readiness",
            "points": round(readiness_points, 1),
            "max": WEIGHT_READINESS,
            "detail": (
                f"{len(bookable_items)} of {len(items)} listings are live with open slots"
                if items else "Add a listing with an open time slot"
            ),
        },
    ]

    # --- Recent activity --------------------------------------------------
    recent = []
    for booking in sorted(bookings, key=lambda b: b.starts_at, reverse=True)[:8]:
        item = _safe_ref(booking, "item")
        renter = _safe_ref(booking, "renter")
        if booking.status == "Cancelled":
            state = "Cancelled"
        elif booking.ends_at <= now:
            state = "Completed"
        elif booking.starts_at <= now:
            state = "Ongoing"
        else:
            state = "Upcoming"
        recent.append(
            {
                "item_name": item.name if item else "Removed item",
                "renter_name": renter.name if renter else "Removed renter",
                "starts_at": booking.starts_at,
                "ends_at": booking.ends_at,
                "total_price": float(booking.total_price or 0),
                "state": state,
            }
        )

    return {
        "generated_at": now,
        "totals": {
            "earned": round(earned, 2),
            "scheduled": round(scheduled, 2),
            "lifetime": round(earned + scheduled, 2),
            "lost_to_cancellations": round(lost_to_cancellations, 2),
            "average_per_rental": round(earned / len(completed), 2) if completed else 0.0,
            "rental_days": rental_days,
        },
        "volume": {
            "listings": len(items),
            "items_lent": len(lent_item_ids),
            "idle_items": len(idle_items),
            "times_lent": len(active),
            "completed": len(completed),
            "ongoing": len(ongoing),
            "upcoming": len(upcoming),
            "cancelled": len(cancelled),
            "unique_renters": len(renter_ids),
            "repeat_renters": len(repeat_renter_ids),
        },
        "ratings": {
            "average": round(average_rating, 2),
            "count": rating_count,
            "spread": rating_spread,
        },
        "trust": {
            "score": trust_score,
            "grade": grade,
            "hint": grade_hint,
            "breakdown": breakdown,
        },
        "monthly": monthly,
        "peak_month_earning": peak_month_earning,
        "items": item_rows,
        "recent": recent,
    }


@lender_bp.route("/lender/analytics", methods=["GET"])
@role_required("Lender")
def analytics():
    user = current_user()
    data = build_lender_analytics(user)
    return render_template("lender_analytics.html", user=user, a=data)


@lender_bp.route("/api/lender/analytics", methods=["GET"])
@api_role_required("Lender")
def api_lender_analytics():
    user = current_user()
    data = build_lender_analytics(user)

    payload = dict(data)
    payload["generated_at"] = data["generated_at"].replace(microsecond=0).isoformat() + "Z"
    payload["items"] = [
        {**row, "last_lent_at": row["last_lent_at"].isoformat() + "Z" if row["last_lent_at"] else None}
        for row in data["items"]
    ]
    payload["recent"] = [
        {
            **row,
            "starts_at": row["starts_at"].isoformat() + "Z",
            "ends_at": row["ends_at"].isoformat() + "Z",
        }
        for row in data["recent"]
    ]
    payload["lender"] = {"id": str(user.id), "name": user.name}
    return jsonify(payload)
