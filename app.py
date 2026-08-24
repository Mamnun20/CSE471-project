"""
app.py
Flask application entry point for BharaKorbo: registration/login and the
Lender & Renter dashboards with item management.
"""
import os
import datetime
from functools import wraps

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
)
from mongoengine import connect, ValidationError, NotUniqueError

from models import User, Notification
from modules import lender_bp, renter_bp, admin_bp, support_bp, notifications_bp
from modules.realtime import init_realtime

app = Flask(__name__, template_folder="templates")
app.register_blueprint(lender_bp)
app.register_blueprint(renter_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(support_bp)
app.register_blueprint(notifications_bp)
app.config["UPLOAD_FOLDER"] = os.path.join(os.path.dirname(__file__), "static", "uploads")
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024 * 1024
app.config["GOOGLE_MAPS_API_KEY"] = os.environ.get("GOOGLE_MAPS_API_KEY", "")

# --- Configuration -----------------------------------------------------
# Fill these in for your local environment (see notes at the end of the
# delivery for what must be set before running).
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "dev-secret-key-change-me")
MONGODB_URI = os.environ.get(
    "MONGODB_URI",
    "mongodb+srv://arazkhan:araz123@cluster0.esd8rki.mongodb.net/bharakorbo?appName=Cluster0",
)

connect(host=MONGODB_URI, serverSelectionTimeoutMS=5000)

# --- Live notifications ---------------------------------------------------
# Returns None if flask-socketio is not installed; the app still runs and the
# browser falls back to polling /api/notifications.
socketio = init_realtime(app)


# --- Auth helpers --------------------------------------------------------
def login_required(view_func):
    @wraps(view_func)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)

    return wrapped


def current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return User.objects(id=user_id).first()

#23101007
@app.context_processor
def inject_current_user():
    return {"current_user": current_user()}

#23101007


@app.context_processor
def inject_notification_state():
    """Unread badge count for the bell in base.html, on every page."""
    user_id = session.get("user_id")
    if not user_id:
        return {"unread_notifications": 0, "realtime_enabled": False}
    return {
        "unread_notifications": Notification.objects(
            user=user_id, is_read=False
        ).count(),
        "realtime_enabled": socketio is not None,
    }


# --- Root / role-based redirect ------------------------------------------
@app.route("/")
def dashboard_redirect():
    if not session.get("user_id"):
        return render_template("base.html", landing=True)
    if session.get("role") == "Admin":
        return redirect(url_for("admin.dashboard"))
    if session.get("role") == "Lender":
        return redirect(url_for("lender.lender_dashboard"))
    return redirect(url_for("renter.renter_dashboard"))


# --- Registration ----------------------------------------------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        phone = request.form.get("phone", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        role = request.form.get("role", "")

        # --- Validation ---
        errors = []
        if not name:
            errors.append("Name is required.")
        if not email:
            errors.append("Email is required.")
        if not phone:
            errors.append("Phone number is required.")
        if role not in ("Renter", "Lender"):
            errors.append("Please select a valid role.")
        if len(password) < 8:
            errors.append("Password must be at least 8 characters long.")
        if password != confirm_password:
            errors.append("Passwords do not match.")

        if errors:
            for err in errors:
                flash(err, "error")
            return render_template("register.html", form=request.form)

        user = User(name=name, email=email, phone=phone, role=role)
        user.set_password(password)
        try:
            user.save()
        except NotUniqueError:
            flash("An account with that email already exists.", "error")
            return render_template("register.html", form=request.form)
        except ValidationError as exc:
            flash(f"Could not create account: {exc}", "error")
            return render_template("register.html", form=request.form)

        flash("Account created successfully. Please log in.", "success")
        return redirect(url_for("login"))

    return render_template("register.html", form={})


# --- Login / Logout ---------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = User.objects(email=email).first()
        if not user or not user.check_password(password):
            flash("Invalid email or password.", "error")
            return render_template("login.html", email=email)

        session["user_id"] = str(user.id)
        session["role"] = user.role
        session["name"] = user.name

        flash(f"Welcome back, {user.name}!", "success")
        if user.role == "Admin":
            return redirect(url_for("admin.dashboard"))
        if user.role == "Lender":
            return redirect(url_for("lender.lender_dashboard"))
        return redirect(url_for("renter.renter_dashboard"))

    return render_template("login.html", email="")


@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("dashboard_redirect"))




if __name__ == "__main__":
    port = int(os.environ.get("PORT", "1007"))
    if socketio is not None:
        # socketio.run wraps app.run and adds the WebSocket handshake route.
        socketio.run(app, debug=True, port=port, allow_unsafe_werkzeug=True)
    else:
        app.run(debug=True, port=port)
