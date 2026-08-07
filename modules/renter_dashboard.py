import datetime
from collections import defaultdict

from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from mongoengine.queryset.visitor import Q

from models import User, Item, WishlistItem, Review, AvailabilitySlot
from modules.uploads import save_upload_file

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


def _parse_float(value):
    if value in (None, ""):
        return None
    return float(value)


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

    query = Q(is_available=True)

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

    if min_rating is not None:
        items = [item for item in items if item.lender_average_rating >= min_rating]

    filters = {
        "q": search_term,
        "location": location,
        "condition": condition,
        "max_price": max_price_raw,
        "min_lender_rating": min_rating_raw,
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
    item = Item.objects(id=item_id, is_available=True).first()
    if not item:
        flash("Item not found.", "error")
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
    related_items = list(Item.objects(lender=item.lender, is_available=True, id__ne=item.id).order_by("-created_at")[:3])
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

    items = list(Item.objects(lender=lender).order_by("-created_at"))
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
