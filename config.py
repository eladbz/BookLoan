import os
import tempfile

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


def _database_uri() -> str:
    """SQLAlchemy URI.

    Production (Render free tier): a managed PostgreSQL instance, provided as the
    DATABASE_URL env var. Local development: a SQLite file under ./data.

    All durable state (users, roster, distributions, settings, uploaded logo)
    lives in this database — nothing relies on a persistent disk, so the app runs
    on Render's free tier where the container filesystem is ephemeral.
    """
    url = os.environ.get('DATABASE_URL')
    if url:
        # SQLAlchemy requires the 'postgresql://' scheme; Render may hand out
        # the legacy 'postgres://'. Normalize it.
        if url.startswith('postgres://'):
            url = url.replace('postgres://', 'postgresql://', 1)
        return url
    # Local dev fallback.
    os.makedirs(os.path.join(BASE_DIR, 'data'), exist_ok=True)
    return 'sqlite:///' + os.path.join(BASE_DIR, 'data', 'books.sqlite3')


class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'dev-key-please-change'

    SQLALCHEMY_DATABASE_URI = _database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # Free-tier Postgres drops idle connections; pre-ping avoids stale-conn errors.
    SQLALCHEMY_ENGINE_OPTIONS = {'pool_pre_ping': True, 'pool_recycle': 280}

    # Scratch space for a roster file staged between the preview and confirm
    # steps. This is transient (used within one admin session), so the ephemeral
    # filesystem is fine here — no durability required.
    TMP_DIR = os.environ.get('TMP_DIR') or os.path.join(tempfile.gettempdir(), 'book-loan')

    # Default logo shipped with the app, used until an admin uploads one.
    DEFAULT_LOGO = os.path.join(BASE_DIR, 'app', 'static', 'images', 'logo.jpg')

    MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB cap for any upload
    ALLOWED_LOGO_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}

    DEFAULT_SCHOOL_NAME = 'מערכת השאלת ספרים'
