# Admin Panel + Live Notifications — setup

## 1. Install the one new dependency

```bash
pip install -r requirements.txt          # adds flask-socketio
```

Optional. If you skip it the app still runs: notifications fall back to
polling every 20 seconds instead of instant pushes, and a warning is logged
at startup.

## 2. Create the admin account (run once)

```bash
python bootstrap_admin.py
```

Default credentials: **admin@bharakorbo.com / admin12345** — override with
`ADMIN_EMAIL` and `ADMIN_PASSWORD` env vars, and change the password after
first login.

This script also backfills existing data: every current user is set to Good
standing and every existing listing is auto-approved, so your renter
dashboard does not go empty the first time you run the new code.

**Run it before starting the app**, or existing listings will disappear from
search until you approve them by hand.

## 3. Run

```bash
python app.py
```

Log in with the admin email and you land on `/admin`.

## Files

| File | Action |
|---|---|
| `modules/admin_panel.py` | new — admin blueprint |
| `modules/support.py` | new — user-facing tickets |
| `modules/notifications.py` | new — alert creation + JSON API |
| `modules/realtime.py` | new — Socket.IO transport |
| `templates/admin_dashboard.html` | new |
| `templates/admin_listings.html` | new |
| `templates/admin_tickets.html` | new |
| `templates/admin_ticket_detail.html` | new |
| `templates/admin_users.html` | new |
| `templates/support.html` | new |
| `templates/support_ticket.html` | new |
| `templates/notifications.html` | new |
| `bootstrap_admin.py` | new — run once |
| `models.py` | modified — Admin role, standing, moderation fields, 2 new documents |
| `app.py` | modified — blueprints, Socket.IO init, admin redirects |
| `modules/__init__.py` | modified — exports new blueprints |
| `modules/lender_dashboard.py` | modified — moderation + waitlist alerts |
| `modules/renter_dashboard.py` | modified — approval + standing gates, alerts |
| `templates/base.html` | modified — nav links + notification bell |
| `templates/lender_dashboard.html` | modified — moderation badges, Analytics/Support links |
| `requirements.txt` | modified |

## Navigation map

Everything is reachable from the navbar, which changes by role.

**Admin** — Admin · Listings · Tickets · Users, plus the bell.
- `/admin` — counters, listing queue, latest tickets
- `/admin/listings` — moderation queue, filter by status, bulk approve/reject
- `/admin/tickets` → `/admin/tickets/<id>` — reply, set status, act on the account
- `/admin/users` — filter by role/standing, warn/suspend/reinstate
- `/api/admin/overview` — JSON counters

**Lender** — Dashboard · Analytics · Support · bell.
Listing cards now show Awaiting review / Approved / Rejected with the admin's note.

**Renter** — Browse · Support · bell.

**Everyone** — bell dropdown → `/notifications` for the full history.

## How the gates work

Three checks enforce "only good standing appears and books":

1. `_visible_items_query()` in `renter_dashboard.py` — every renter-facing
   query starts from `is_available AND moderation_status == "Approved" AND
   lender not suspended`. Used by search, item detail, related items, and the
   availability API.
2. `lender_profile_public` — suspended lenders' profiles 302 away; only
   approved listings show.
3. `_booking_block_reason()` — called at the top of the booking API. Refuses
   with 403 when the renter is not in good standing, the item is not approved,
   or the lender is suspended.

Editing an approved listing resets it to Pending, so a lender cannot get a
bland item approved and then swap in different content.

## Notification triggers

| Event | Who is alerted | Kind |
|---|---|---|
| Renter books an item | the lender | `booking` |
| Renter cancels | the lender, then everyone wishlisting the item | `booking`, `waitlist` |
| Lender publishes a new slot | everyone wishlisting the item | `waitlist` |
| Admin approves/rejects a listing | the lender | `moderation` |
| Admin changes account standing | that user | `moderation` |
| User opens or replies to a ticket | all admins | `support` |
| Admin replies or changes ticket status | the reporter | `support` |

The wishlist doubles as the waitlist — that is what "waitlist opening" means
here.

## How the realtime layer works

Every logged-in browser opens a Socket.IO connection. On connect the server
reads `session["user_id"]` from the signed Flask cookie and puts that socket
into a private room named `user:<id>`. Sending an alert is then an emit to
that room, so it reaches every tab that user has open and nobody else's. An
anonymous socket is rejected at the handshake.

Alerts are **written to MongoDB first, pushed second**. The database is the
source of truth and the socket is best-effort, so a user who was offline still
sees the alert on their next page load. That same design is what lets the
polling fallback work unchanged.

`async_mode="threading"` means no eventlet or gevent is needed — it runs on
the plain Flask dev server.
