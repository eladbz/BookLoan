from flask import render_template, redirect, url_for, request, flash
from flask_login import login_user, logout_user, current_user

from app.auth import bp
from app.models import User, admin_exists


@bp.route('/setup', methods=['GET', 'POST'])
def setup():
    """First-run admin bootstrap (§3.0). Available only while no admin exists."""
    if admin_exists():
        return redirect(url_for('auth.login'))

    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        confirm = request.form.get('confirm_password') or ''

        if not username or not password:
            flash('יש להזין שם משתמש וסיסמה.')
            return render_template('auth/setup.html')
        if password != confirm:
            flash('הסיסמאות אינן תואמות.')
            return render_template('auth/setup.html')

        user, reason = User.create_first_admin(username, password)
        if user is None and reason == 'admin_exists':
            # Lost the race to another setup submission — fail gracefully.
            flash('כבר קיים מנהל מערכת. אנא התחבר.')
            return redirect(url_for('auth.login'))
        if user is None:
            flash('שם המשתמש כבר תפוס. נסה שם אחר.')
            return render_template('auth/setup.html')

        login_user(user)
        flash('חשבון המנהל נוצר בהצלחה. ברוך הבא!')
        return redirect(url_for('main.index'))

    return render_template('auth/setup.html')


@bp.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('main.index'))

    if request.method == 'POST':
        username = request.form.get('username') or ''
        password = request.form.get('password') or ''
        user = User.get_by_username(username)
        if user and user.verify_password(password):
            login_user(user)
            return redirect(url_for('main.index'))
        flash('שם משתמש או סיסמה שגויים')

    return render_template('auth/login.html')


@bp.route('/logout', methods=['POST'])
def logout():
    logout_user()
    return redirect(url_for('auth.login'))
