"""
bootstrap_admin.py
Run this ONCE after pulling the admin + notifications feature.

    python bootstrap_admin.py

It does two things:

1. Creates an administrator account. There is no "sign up as admin" on the
   registration form on purpose - an admin can only be made by someone with
   access to the server, which is the point of the role.

2. Backfills the two new fields on documents that already exist. Listings
   created before this feature have no moderation_status, so without this step
   they would sit in the pending queue and vanish from renter search.

Override the defaults with environment variables:

    ADMIN_EMAIL=you@example.com ADMIN_PASSWORD=something-long python bootstrap_admin.py
"""
import os
import sys

from mongoengine import connect

from models import User, Item

try:
    import api_keys
except ImportError:
    api_keys = None

MONGODB_URI = os.environ.get("MONGODB_URI") or (
    getattr(api_keys, "MONGODB_URI", "") if api_keys else ""
)
if not MONGODB_URI:
    print(
        "MONGODB_URI is not set. Either export it, or copy api_keys.example.py "
        "to api_keys.py and put your connection string there."
    )
    sys.exit(1)

ADMIN_NAME = os.environ.get("ADMIN_NAME", "BharaKorbo Admin")
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "admin@bharakorbo.com").lower()
ADMIN_PHONE = os.environ.get("ADMIN_PHONE", "01700000000")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin12345")


def create_admin():
    existing = User.objects(email=ADMIN_EMAIL).first()
    if existing:
        if existing.role != "Admin":
            existing.role = "Admin"
            existing.save()
            print(f"  Promoted existing account {ADMIN_EMAIL} to Admin.")
        else:
            print(f"  Admin {ADMIN_EMAIL} already exists - leaving it alone.")
        return existing

    admin = User(
        name=ADMIN_NAME,
        email=ADMIN_EMAIL,
        phone=ADMIN_PHONE,
        role="Admin",
        standing="Good",
    )
    admin.set_password(ADMIN_PASSWORD)
    admin.save()
    print(f"  Created admin: {ADMIN_EMAIL} / {ADMIN_PASSWORD}")
    print("  Change that password after your first login.")
    return admin


def backfill():
    # Every pre-existing user counts as being in good standing.
    users_fixed = User.objects(standing__exists=False).update(set__standing="Good")
    print(f"  Users given a standing: {users_fixed}")

    # Approve listings that existed before moderation was introduced, so the
    # renter dashboard does not suddenly go empty.
    items_fixed = Item.objects(moderation_status__exists=False).update(
        set__moderation_status="Approved"
    )
    print(f"  Pre-existing listings auto-approved: {items_fixed}")

    print(f"  Pending queue now holds: {Item.objects(moderation_status='Pending').count()}")


if __name__ == "__main__":
    print("Connecting to MongoDB...")
    try:
        connect(host=MONGODB_URI, serverSelectionTimeoutMS=8000)
    except Exception as exc:
        print(f"Could not connect: {exc}")
        sys.exit(1)

    print("Creating administrator...")
    create_admin()
    print("Backfilling existing documents...")
    backfill()
    print("\nDone. Log in at /login with the admin email to reach /admin.")
