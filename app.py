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
    send_from_directory,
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

# --- Configuration --------------------------------------------------------
# Secrets are read from environment variables first (this is how Vercel,
# Render, and every other host supplies them). For local development they can
# instead live in api_keys.py, which is git-ignored so nothing secret is ever
# committed. Copy api_keys.example.py to api_keys.py and fill it in.
try:
    import api_keys
except ImportError:
    api_keys = None


def get_secret(name, default=""):
    """Environment variable first, then local api_keys.py, then the default."""
    value = os.environ.get(name)
    if value:
        return value
    if api_keys is not None:
        return getattr(api_keys, name, "") or default
    return default

#23101007
# True when running as a Vercel serverless function. Vercel sets this itself.
IS_SERVERLESS = bool(os.environ.get("VERCEL"))

app = Flask(__name__, template_folder="templates")
app.register_blueprint(lender_bp)
app.register_blueprint(renter_bp)
app.register_blueprint(admin_bp)
app.register_blueprint(support_bp)
app.register_blueprint(notifications_bp)

# Serverless filesystems are read-only apart from /tmp, so writing into
# static/uploads there raises OSError at import and the app never boots.
app.config["UPLOAD_FOLDER"] = (
    "/tmp/uploads"
    if IS_SERVERLESS
    else os.path.join(os.path.dirname(__file__), "static", "uploads")
)
os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

# Vercel caps request bodies at 4.5 MB; a 16 MB limit would let a browser
# start an upload that the platform kills halfway through.
app.config["MAX_CONTENT_LENGTH"] = (4 * 1024 * 1024) if IS_SERVERLESS else (16 * 1024 * 1024)
app.config["GOOGLE_MAPS_API_KEY"] = get_secret("GOOGLE_MAPS_API_KEY", "")
app.config["SECRET_KEY"] = get_secret("SECRET_KEY", "dev-secret-key-change-me")

MONGODB_URI = get_secret("MONGODB_URI")
if not MONGODB_URI:
    raise RuntimeError(
        "MONGODB_URI is not set. Add it as an environment variable, or copy "
        "api_keys.example.py to api_keys.py and put the connection string there."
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


# --- Uploaded media -------------------------------------------------------
@app.route("/media/<path:filename>")
def uploaded_media(filename):
    """Serve an uploaded image.

    Locally this is the same as /static/uploads/..., but on a serverless host
    the file lives in /tmp, which Flask's static handler does not cover.
    """
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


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
