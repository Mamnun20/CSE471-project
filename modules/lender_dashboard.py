from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from models import User, Item
from modules.uploads import save_upload_file
import datetime

lender_bp = Blueprint("lender", __name__, template_folder="../templates")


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


@lender_bp.route("/lender/dashboard", methods=["GET", "POST"])
@role_required("Lender")
def lender_dashboard():
    user = current_user()

    items = Item.objects(lender=user).order_by("-created_at")
    return render_template("lender_dashboard.html", user=user, items=items)


@lender_bp.route("/lender/listing/new", methods=["GET", "POST"])
@role_required("Lender")
def new_listing():
    user = current_user()

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        condition = request.form.get("condition", "")
        description = request.form.get("description", "").strip()
        location = request.form.get("location", "").strip()
        media_files = request.files.getlist("media_files")
        media_raw = request.form.get("media", "").strip()
        rental_fee = request.form.get("rental_fee", "")
        available_from = request.form.get("available_from", "")
        available_to = request.form.get("available_to", "")

        if not name or condition not in ("New", "Like New", "Good", "Fair", "Worn"):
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
        flash("Item listed successfully.", "success")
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


@lender_bp.route("/lender/items/create", methods=["POST"])
@role_required("Lender")
def create_item():
    user = current_user()

    name = request.form.get("name", "").strip()
    condition = request.form.get("condition", "")
    description = request.form.get("description", "").strip()
    media_files = request.files.getlist("media_files")
    media_raw = request.form.get("media", "").strip()
    rental_fee = request.form.get("rental_fee", "")
    available_from = request.form.get("available_from", "")
    available_to = request.form.get("available_to", "")

    if not name or condition not in ("New", "Like New", "Good", "Fair", "Worn"):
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
    flash("Item listed successfully.", "success")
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
    media_files = request.files.getlist("media_files")
    media_raw = request.form.get("media", "").strip()
    rental_fee = request.form.get("rental_fee", "")
    is_available = request.form.get("is_available") == "on"
    available_from = request.form.get("available_from", "")
    available_to = request.form.get("available_to", "")

    if not name or condition not in ("New", "Like New", "Good", "Fair", "Worn"):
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
    item.save()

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
