"""
models.py
MongoEngine document definitions for BharaKorbo.
"""
import datetime

from mongoengine import (
    Document,
    EmbeddedDocument,
    EmbeddedDocumentListField,
    StringField,
    EmailField,
    ReferenceField,
    ListField,
    FloatField,
    BooleanField,
    DateTimeField,
    IntField,
    CASCADE,
    NULLIFY,
)
from werkzeug.security import generate_password_hash, check_password_hash


class User(Document):
    """A registered user of BharaKorbo, either a Renter or a Lender."""

    name = StringField(required=True, max_length=100)
    email = EmailField(required=True, unique=True)
    phone = StringField(required=True, max_length=20)
    password_hash = StringField(required=True)
    role = StringField(required=True, choices=("Renter", "Lender", "Admin"))
    profile_picture = StringField(default="")
    # Moderation standing. Only users in "Good" standing are shown in search
    # (lenders) or allowed to book (renters).
    standing = StringField(
        required=True, choices=("Good", "Warned", "Suspended"), default="Good"
    )
    standing_note = StringField(max_length=300, default="")
    created_at = DateTimeField(default=datetime.datetime.utcnow)

    meta = {
        "collection": "users",
        "indexes": ["email", "role", "standing"],
    }

    @property
    def in_good_standing(self):
        """True when the account has not been warned or suspended by an admin."""
        return self.standing == "Good"

    def set_password(self, raw_password):
        """Hash and store the given plaintext password. Never store plaintext."""
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password):
        """Verify a plaintext password against the stored hash."""
        return check_password_hash(self.password_hash, raw_password)


class Item(Document):
    """An item listed by a Lender that can be rented out."""

    lender = ReferenceField(User, required=True, reverse_delete_rule=CASCADE)
    name = StringField(required=True, max_length=150)
    condition = StringField(
        required=True, choices=("New", "Like New", "Good", "Fair", "Worn")
    )
    description = StringField(max_length=1000, default="")
    location = StringField(max_length=300, default="")
    # Media content stored as file paths or URLs (e.g. uploaded image paths or external links).
    media = ListField(StringField(max_length=500), default=list)
    rental_fee = FloatField(required=True, min_value=0)
    is_available = BooleanField(default=True)
    available_from = DateTimeField(null=True)
    available_to = DateTimeField(null=True)
    # --- Admin moderation -------------------------------------------------
    # New listings start as "Pending" and stay out of renter search until an
    # administrator approves them.
    moderation_status = StringField(
        required=True,
        choices=("Pending", "Approved", "Rejected"),
        default="Pending",
    )
    moderation_note = StringField(max_length=500, default="")
    reviewed_at = DateTimeField(null=True)
    reviewed_by = ReferenceField("User", null=True, reverse_delete_rule=NULLIFY)
    created_at = DateTimeField(default=datetime.datetime.utcnow)
    updated_at = DateTimeField(default=datetime.datetime.utcnow)

    meta = {
        "collection": "items",
        "indexes": ["lender", "is_available", "moderation_status"],
    }

    @property
    def is_public(self):
        """Visible to renters only when approved and switched on by the lender."""
        return self.moderation_status == "Approved" and self.is_available


class WishlistItem(Document):
    """Join document representing a Renter's wishlist entry for an Item."""

    renter = ReferenceField(User, required=True, reverse_delete_rule=CASCADE)
    item = ReferenceField(Item, required=True, reverse_delete_rule=CASCADE)
    added_at = DateTimeField(default=datetime.datetime.utcnow)

    meta = {
        "collection": "wishlist_items",
        "indexes": [{"fields": ("renter", "item"), "unique": True}],
    }

#23101007
class Review(Document):
    """A renter review for an item and its lender."""

    reviewer = ReferenceField(User, required=True, reverse_delete_rule=CASCADE)
    item = ReferenceField(Item, required=True, reverse_delete_rule=CASCADE)
    lender = ReferenceField(User, required=True, reverse_delete_rule=CASCADE)
    rating = IntField(required=True, min_value=1, max_value=5)
    comment = StringField(max_length=1000, default="")
    created_at = DateTimeField(default=datetime.datetime.utcnow)

    meta = {
        "collection": "reviews",
        "indexes": [
            {"fields": ("reviewer", "item"), "unique": True},
            "lender",
            "item",
            "rating",
        ],
    }


class AvailabilitySlot(Document):
    """A lender-defined time window when an item can be picked up or rented."""

    lender = ReferenceField(User, required=True, reverse_delete_rule=CASCADE)
    item = ReferenceField(Item, required=True, reverse_delete_rule=CASCADE)
    starts_at = DateTimeField(required=True)
    ends_at = DateTimeField(required=True)
    note = StringField(max_length=200, default="")
    is_booked = BooleanField(default=False)
    created_at = DateTimeField(default=datetime.datetime.utcnow)

    meta = {
        "collection": "availability_slots",
        "indexes": ["item", "lender", "starts_at", "ends_at"],
    }
#23101007


class ItemBooking(Document):
    """A renter booking request/confirmation for an item's rental period."""

    renter = ReferenceField(User, required=True, reverse_delete_rule=CASCADE)
    lender = ReferenceField(User, required=True, reverse_delete_rule=CASCADE)
    item = ReferenceField(Item, required=True, reverse_delete_rule=CASCADE)
    starts_at = DateTimeField(required=True)
    ends_at = DateTimeField(required=True)
    status = StringField(required=True, choices=("Pending", "Confirmed", "Cancelled"), default="Confirmed")
    note = StringField(max_length=300, default="")
    total_price = FloatField(min_value=0, default=0)
    created_at = DateTimeField(default=datetime.datetime.utcnow)
    updated_at = DateTimeField(default=datetime.datetime.utcnow)

    meta = {
        "collection": "item_bookings",
        "indexes": [
            "item",
            "renter",
            "lender",
            "status",
            "starts_at",
            "ends_at",
        ],
    }

# =========================================================================
# Admin Role & Access Management
# =========================================================================
class TicketMessage(EmbeddedDocument):
    """One message in a support thread, from either the user or an admin."""

    author = ReferenceField(User, required=True)
    author_role = StringField(required=True, choices=("Renter", "Lender", "Admin"))
    body = StringField(required=True, max_length=2000)
    created_at = DateTimeField(default=datetime.datetime.utcnow)


class SupportTicket(Document):
    """A query or complaint raised by a Renter or Lender for admins to handle."""

    reporter = ReferenceField(User, required=True, reverse_delete_rule=CASCADE)
    subject = StringField(required=True, max_length=150)
    category = StringField(
        required=True,
        choices=("Query", "Complaint", "Report a user", "Report a listing"),
        default="Query",
    )
    # Optional targets, set when the ticket is about a specific user or listing.
    about_user = ReferenceField(User, null=True, reverse_delete_rule=NULLIFY)
    about_item = ReferenceField("Item", null=True, reverse_delete_rule=NULLIFY)
    status = StringField(
        required=True,
        choices=("Open", "In Progress", "Resolved", "Dismissed"),
        default="Open",
    )
    messages = EmbeddedDocumentListField(TicketMessage)
    action_taken = StringField(max_length=300, default="")
    handled_by = ReferenceField(User, null=True, reverse_delete_rule=NULLIFY)
    created_at = DateTimeField(default=datetime.datetime.utcnow)
    updated_at = DateTimeField(default=datetime.datetime.utcnow)

    meta = {
        "collection": "support_tickets",
        "indexes": ["reporter", "status", "category", "-created_at"],
    }


# =========================================================================
# Live Notification System
# =========================================================================
class Notification(Document):
    """An in-app alert for one user, pushed over Socket.IO when they are online."""

    user = ReferenceField(User, required=True, reverse_delete_rule=CASCADE)
    kind = StringField(
        required=True,
        choices=("booking", "moderation", "support", "waitlist", "system"),
        default="system",
    )
    title = StringField(required=True, max_length=150)
    body = StringField(max_length=500, default="")
    # Relative URL the alert links to, e.g. /lender/dashboard
    link = StringField(max_length=300, default="")
    is_read = BooleanField(default=False)
    created_at = DateTimeField(default=datetime.datetime.utcnow)

    meta = {
        "collection": "notifications",
        "indexes": [
            "user",
            "is_read",
            "-created_at",
            {"fields": ("user", "is_read")},
        ],
    }

    def to_payload(self):
        """Shape used by both the JSON API and the Socket.IO push."""
        return {
            "id": str(self.id),
            "kind": self.kind,
            "title": self.title,
            "body": self.body,
            "link": self.link,
            "is_read": bool(self.is_read),
            "created_at": self.created_at.replace(microsecond=0).isoformat() + "Z",
        }
