"""ORM models and data-access helpers (SQLAlchemy).

Works on both SQLite (local dev) and PostgreSQL (Render free tier) unchanged.
All durable state lives here — including the uploaded logo (stored as bytes in
the DB) so nothing depends on a persistent disk.
"""
from datetime import datetime

from flask_login import UserMixin
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash, check_password_hash

from app import db, login_manager


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
class User(UserMixin, db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_admin = db.Column(db.Boolean, nullable=False, default=False)

    # --- lookups -----------------------------------------------------------
    @staticmethod
    def get_by_username(username):
        if not username:
            return None
        return User.query.filter(
            func.lower(User.username) == username.strip().lower()
        ).first()

    @staticmethod
    def get_by_id(user_id):
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    @staticmethod
    def all():
        return User.query.order_by(User.username).all()

    # --- mutations ---------------------------------------------------------
    @staticmethod
    def create(username, password, is_admin=False):
        """Create a user. Returns User, or None if the username is taken."""
        if User.get_by_username(username):
            return None
        user = User(username=username.strip(),
                    password_hash=generate_password_hash(password),
                    is_admin=bool(is_admin))
        db.session.add(user)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return None
        return user

    @staticmethod
    def create_first_admin(username, password):
        """Atomically create the very first admin (§3.0).

        Uses a unique 'admin_bootstrapped' settings row as a single-winner lock,
        committed together with the admin user, so a race produces exactly one
        admin (never two, never a crash). Returns (User, None) or (None, reason).
        """
        if User.get_by_username(username):
            return None, 'username_taken'
        try:
            db.session.add(Setting(key='admin_bootstrapped', value='1'))
            db.session.flush()  # raises IntegrityError if another setup won
            if User.query.filter_by(is_admin=True).first():
                db.session.rollback()
                return None, 'admin_exists'
            user = User(username=username.strip(),
                        password_hash=generate_password_hash(password),
                        is_admin=True)
            db.session.add(user)
            db.session.commit()
            return user, None
        except IntegrityError:
            db.session.rollback()
            if admin_exists():
                return None, 'admin_exists'
            return None, 'username_taken'

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
        db.session.commit()

    def set_admin(self, is_admin):
        self.is_admin = bool(is_admin)
        db.session.commit()

    def delete(self):
        db.session.delete(self)
        db.session.commit()

    def verify_password(self, password):
        return check_password_hash(self.password_hash, password)


class Student(db.Model):
    __tablename__ = 'students'
    # 9-char string, leading zeros preserved (§4.1).
    student_id = db.Column(db.String(20), primary_key=True)
    name = db.Column(db.String(255), nullable=False)
    grade = db.Column(db.Integer, nullable=False)      # canonical level 1..6
    class_num = db.Column(db.Integer, nullable=False, default=0)


class Distribution(db.Model):
    __tablename__ = 'distributions'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.String(20), unique=True, nullable=False)
    student_name = db.Column(db.String(255), nullable=False)
    receiver = db.Column(db.String(255), nullable=False)
    grade = db.Column(db.Integer, nullable=False)       # snapshot (§3.2.1)
    class_num = db.Column(db.Integer, nullable=False, default=0)
    recorded_by = db.Column(db.String(150))
    created_at = db.Column(db.String(32), nullable=False)


class Setting(db.Model):
    __tablename__ = 'settings'
    key = db.Column(db.String(100), primary_key=True)
    value = db.Column(db.Text)


class Asset(db.Model):
    """Binary assets (the uploaded logo) stored in the DB for free-tier durability."""
    __tablename__ = 'assets'
    name = db.Column(db.String(100), primary_key=True)
    mimetype = db.Column(db.String(100), nullable=False)
    content = db.Column(db.LargeBinary, nullable=False)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def admin_exists() -> bool:
    return User.query.filter_by(is_admin=True).first() is not None


def admin_count() -> int:
    return User.query.filter_by(is_admin=True).count()


def get_setting(key, default=None):
    row = db.session.get(Setting, key)
    return row.value if row else default


def set_setting(key, value):
    row = db.session.get(Setting, key)
    if row:
        row.value = value
    else:
        db.session.add(Setting(key=key, value=value))
    db.session.commit()


def get_logo():
    """Return (content_bytes, mimetype) for the uploaded logo, or None."""
    asset = db.session.get(Asset, 'logo')
    return (asset.content, asset.mimetype) if asset else None


def set_logo(content, mimetype):
    asset = db.session.get(Asset, 'logo')
    if asset:
        asset.content = content
        asset.mimetype = mimetype
    else:
        db.session.add(Asset(name='logo', content=content, mimetype=mimetype))
    db.session.commit()


@login_manager.user_loader
def load_user(user_id):
    return User.get_by_id(user_id)
