from .lender_dashboard import lender_bp
from .renter_dashboard import renter_bp
from .admin_panel import admin_bp
from .support import support_bp
from .notifications import notifications_bp

# Analytics routes hang off lender_bp, so importing the module is enough to
# register /lender/analytics and /api/lender/analytics. Keep this import last.
from . import lender_analytics  # noqa: F401,E402
