# BharaKorbo REST API Documentation (Feature Submission)

Base URL: `http://127.0.0.1:1007`
Authentication: Session cookie after login (`Cookie: session=...`).

## Feature 1: Renter Dashboard Wishlist Item Details

### 1) Get Wishlist Item Details

- Endpoint URL: `http://127.0.0.1:1007/api/renter/wishlist`
- HTTP Method: `GET`
- Headers: `Accept: application/json`, `Cookie: session=<session-cookie>`
- Body/Parameters: None

Code snippet:

```python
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

    return jsonify({"count": len(payload), "wishlist": payload})
```

Postman screenshot target: `docs/postman/wishlist-details.png`

## Feature 2: Item Bookings Interactive Calendar

### 2) Get Calendar Events (Renter)

- Endpoint URL: `http://127.0.0.1:1007/api/items/<item_id>/bookings/calendar`
- HTTP Method: `GET`
- Headers: `Accept: application/json`, `Cookie: session=<session-cookie>`
- Body/Parameters: Path param `item_id`

Code snippet:

```python
@renter_bp.route("/api/items/<item_id>/bookings/calendar", methods=["GET"])
@api_role_required("Renter")
def api_item_booking_calendar(item_id):
    item = Item.objects(id=item_id).first()
    if not item:
        return jsonify({"error": "Item not found."}), 404

    availability_slots = list(AvailabilitySlot.objects(item=item).order_by("starts_at"))
    active_bookings = list(
        ItemBooking.objects(item=item, status__in=["Pending", "Confirmed"]).order_by("starts_at")
    )

    events = []
    for slot in availability_slots:
        events.append({"event_type": "availability", "start": _to_iso(slot.starts_at), "end": _to_iso(slot.ends_at)})
    for booking in active_bookings:
        events.append({"event_type": "booking", "start": _to_iso(booking.starts_at), "end": _to_iso(booking.ends_at)})

    return jsonify({"item": {"id": str(item.id), "name": item.name}, "events": events})
```

Postman screenshot target: `docs/postman/calendar-events-renter.png`

### 3) Create Booking for a Certain Period

- Endpoint URL: `http://127.0.0.1:1007/api/items/<item_id>/bookings`
- HTTP Method: `POST`
- Headers: `Content-Type: application/json`, `Accept: application/json`, `Cookie: session=<session-cookie>`
- Body JSON:

```json
{
  "starts_at": "2026-08-20T10:00:00Z",
  "ends_at": "2026-08-22T10:00:00Z",
  "note": "Need item for project demo"
}
```

Code snippet:

```python
@renter_bp.route("/api/items/<item_id>/bookings", methods=["POST"])
@api_role_required("Renter")
def api_create_item_booking(item_id):
    user = current_user()
    item = Item.objects(id=item_id, is_available=True).first()
    payload = request.get_json(silent=True) or {}

    starts_at = _parse_iso_datetime(payload.get("starts_at"))
    ends_at = _parse_iso_datetime(payload.get("ends_at"))

    matching_slot = AvailabilitySlot.objects(
        item=item, is_booked=False, starts_at__lte=starts_at, ends_at__gte=ends_at
    ).first()
    overlapping_booking = ItemBooking.objects(
        item=item,
        status__in=["Pending", "Confirmed"],
        starts_at__lt=ends_at,
        ends_at__gt=starts_at,
    ).first()

    if not matching_slot or overlapping_booking:
        return jsonify({"error": "Invalid booking window."}), 409

    booking = ItemBooking(
        renter=user,
        lender=item.lender,
        item=item,
        starts_at=starts_at,
        ends_at=ends_at,
        status="Confirmed",
    )
    booking.save()
    return jsonify({"message": "Booking confirmed."}), 201
```

Postman screenshot target: `docs/postman/create-booking.png`

### 4) List Current Renter Bookings

- Endpoint URL: `http://127.0.0.1:1007/api/renter/bookings`
- HTTP Method: `GET`
- Headers: `Accept: application/json`, `Cookie: session=<session-cookie>`
- Body/Parameters: None

Code snippet:

```python
@renter_bp.route("/api/renter/bookings", methods=["GET"])
@api_role_required("Renter")
def api_renter_bookings():
    user = current_user()
    bookings = list(ItemBooking.objects(renter=user).order_by("-created_at"))
    return jsonify({"count": len(bookings), "bookings": [_booking_to_payload(b) for b in bookings]})
```

Postman screenshot target: `docs/postman/renter-bookings.png`

### 5) Cancel a Booking

- Endpoint URL: `http://127.0.0.1:1007/api/renter/bookings/<booking_id>`
- HTTP Method: `DELETE`
- Headers: `Accept: application/json`, `Cookie: session=<session-cookie>`
- Body/Parameters: Path param `booking_id`

Code snippet:

```python
@renter_bp.route("/api/renter/bookings/<booking_id>", methods=["DELETE"])
@api_role_required("Renter")
def api_cancel_renter_booking(booking_id):
    user = current_user()
    booking = ItemBooking.objects(id=booking_id, renter=user).first()
    if not booking:
        return jsonify({"error": "Booking not found."}), 404

    booking.status = "Cancelled"
    booking.updated_at = datetime.datetime.utcnow()
    booking.save()
    return jsonify({"message": "Booking cancelled.", "booking": _booking_to_payload(booking)})
```

Postman screenshot target: `docs/postman/cancel-booking.png`

### 6) Filter Items by Date or Week (Renter Calendar Filter)

- Endpoint URL: `http://127.0.0.1:1007/api/items/availability`
- HTTP Method: `GET`
- Headers: `Accept: application/json`, `Cookie: session=<session-cookie>`
- Query params: `available_start=YYYY-MM-DD`, `available_end=YYYY-MM-DD`, `available_week=YYYY-Www`

Code snippet:

```python
@renter_bp.route("/api/items/availability", methods=["GET"])
@api_role_required("Renter")
def api_items_by_availability():
    available_start_raw = request.args.get("available_start", "").strip()
    available_end_raw = request.args.get("available_end", "").strip()
    available_week_raw = request.args.get("available_week", "").strip()

    # Parse date/week range, then filter by overlapping unbooked slots.
    items = list(Item.objects(is_available=True).order_by("-created_at"))
    items, _, _, _ = _add_item_stats(items)
    return jsonify({"count": len(items), "items": [_item_to_api_payload(item) for item in items]})
```

Postman screenshot target: `docs/postman/filter-by-date-week.png`

### 7) Lender Calendar Events for an Item

- Endpoint URL: `http://127.0.0.1:1007/api/lender/items/<item_id>/calendar`
- HTTP Method: `GET`
- Headers: `Accept: application/json`, `Cookie: session=<session-cookie>` (Lender account)
- Body/Parameters: Path param `item_id`

Code snippet:

```python
@lender_bp.route("/api/lender/items/<item_id>/calendar", methods=["GET"])
@api_role_required("Lender")
def api_lender_item_calendar(item_id):
    user = current_user()
    item = Item.objects(id=item_id, lender=user).first()
    slots = list(AvailabilitySlot.objects(item=item).order_by("starts_at"))
    bookings = list(ItemBooking.objects(item=item, status__in=["Pending", "Confirmed"]).order_by("starts_at"))
    return jsonify({"item": {"id": str(item.id), "name": item.name}, "events": events})
```

Postman screenshot target: `docs/postman/lender-calendar-events.png`

### 8) Lender Adds Availability Slot from Calendar

- Endpoint URL: `http://127.0.0.1:1007/api/lender/items/<item_id>/slots`
- HTTP Method: `POST`
- Headers: `Content-Type: application/json`, `Accept: application/json`, `Cookie: session=<session-cookie>` (Lender account)
- Body JSON:

```json
{
  "starts_at": "2026-08-21T09:00:00Z",
  "ends_at": "2026-08-21T18:00:00Z",
  "note": "Office pickup window"
}
```

Code snippet:

```python
@lender_bp.route("/api/lender/items/<item_id>/slots", methods=["POST"])
@api_role_required("Lender")
def api_lender_add_item_slot(item_id):
    user = current_user()
    item = Item.objects(id=item_id, lender=user).first()
    payload = request.get_json(silent=True) or {}
    starts_at = _parse_iso_datetime(payload.get("starts_at"))
    ends_at = _parse_iso_datetime(payload.get("ends_at"))
    slot = AvailabilitySlot(lender=user, item=item, starts_at=starts_at, ends_at=ends_at, note=payload.get("note", ""))
    slot.save()
    return jsonify({"message": "Availability slot added."}), 201
```

Postman screenshot target: `docs/postman/lender-add-slot.png`

## Suggested Postman Flow

1. `POST /login` with form-data (`email`, `password`) to create session cookie.
2. Keep the same cookie/session for all API requests.
3. Run all 8 endpoints and capture one screenshot per endpoint.
4. Optional browser UI check for renter filter: `/renter/dashboard?available_start=2026-08-20&available_end=2026-08-24` or `/renter/dashboard?available_week=2026-W34`.

## Notes

- Server port is configured to `1007` by default (last 4 digits from student id `23101007`).
- You can override the port using environment variable `PORT`.
- Interactive calendar UI is implemented in `templates/item_detail.html` and `templates/lender_dashboard.html`.
