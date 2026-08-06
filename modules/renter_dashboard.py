from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from models import User, Item, WishlistItem
from modules.uploads import save_upload_file

renter_bp = Blueprint("renter", __name__, template_folder="../templates")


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


@renter_bp.route("/renter/dashboard", methods=["GET", "POST"])
@role_required("Renter")
def renter_dashboard():
    user = current_user()

    available_items = Item.objects(is_available=True).order_by("-created_at")
    wishlist_entries = WishlistItem.objects(renter=user)
    wishlisted_item_ids = {str(entry.item.id) for entry in wishlist_entries}

    return render_template(
        "renter_dashboard.html",
        user=user,
        items=available_items,
        wishlist_entries=wishlist_entries,
        wishlisted_item_ids=wishlisted_item_ids,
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
