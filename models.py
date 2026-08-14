"""
models.py
MongoEngine document definitions for BharaKorbo.
"""
import datetime

from mongoengine import (
    Document,
    StringField,
    EmailField,
    ReferenceField,
    ListField,
    FloatField,
    BooleanField,
    DateTimeField,
    IntField,
    CASCADE,
)
from werkzeug.security import generate_password_hash, check_password_hash


class User(Document):
    """A registered user of BharaKorbo, either a Renter or a Lender."""

    name = StringField(required=True, max_length=100)
    email = EmailField(required=True, unique=True)
    phone = StringField(required=True, max_length=20)
    password_hash = StringField(required=True)
    role = StringField(required=True, choices=("Renter", "Lender"))
    profile_picture = StringField(default="")
    created_at = DateTimeField(default=datetime.datetime.utcnow)

    meta = {
        "collection": "users",
        "indexes": ["email"],
    }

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
    created_at = DateTimeField(default=datetime.datetime.utcnow)
    updated_at = DateTimeField(default=datetime.datetime.utcnow)

    meta = {
        "collection": "items",
        "indexes": ["lender", "is_available"],
    }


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