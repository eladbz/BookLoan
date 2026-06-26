import os

from flask import Flask, redirect, url_for, request
from flask_login import LoginManager
from flask_wtf import CSRFProtect
from flask_sqlalchemy import SQLAlchemy

from config import Config

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()


def create_app(config_object=Config):
    app = Flask(__name__)
    app.config.from_object(config_object)

    db.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = 'auth.login'
    login_manager.login_message = 'יש להתחבר כדי להמשיך.'
    csrf.init_app(app)

    # Import models so they register with SQLAlchemy, then create tables.
    from app import models
    with app.app_context():
        db.create_all()
    os.makedirs(app.config['TMP_DIR'], exist_ok=True)

    from app.auth import bp as auth_bp
    app.register_blueprint(auth_bp)
    from app.main import bp as main_bp
    app.register_blueprint(main_bp)

    # --- First-run setup gate (§3.0) --------------------------------------
    SETUP_ALLOWED = {'auth.setup', 'main.health', 'main.logo', 'static'}

    @app.before_request
    def _enforce_setup():
        if request.endpoint in SETUP_ALLOWED:
            return None
        if not models.admin_exists():
            return redirect(url_for('auth.setup'))
        return None

    # --- Branding available to every template (§3.7, §4.4) ----------------
    @app.context_processor
    def _inject_branding():
        try:
            name = models.get_setting('school_name') or app.config['DEFAULT_SCHOOL_NAME']
        except Exception:
            name = app.config['DEFAULT_SCHOOL_NAME']
        return {'school_name': name}

    return app
