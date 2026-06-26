# Backwards-compatible re-export: the User model now lives in app.models.
from app.models import User  # noqa: F401
