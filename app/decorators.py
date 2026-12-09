from functools import wraps

from flask import abort
from flask_login import current_user, login_required


def role_required(*roles):
    """Restrict a view to logged-in users having one of the given roles."""
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if current_user.role not in roles:
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


staff_required = role_required("staff", "admin")
admin_required = role_required("admin")
