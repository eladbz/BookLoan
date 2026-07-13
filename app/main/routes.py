import os
from functools import wraps

from flask import (render_template, redirect, url_for, request, flash, jsonify,
                   send_file, abort, current_app, Response)
from flask_login import login_required, current_user
from werkzeug.utils import secure_filename

from app.main import bp
from app.models import (User, admin_count, get_setting, set_setting,
                        get_logo, set_logo)
from app.grades import normalize_form_grade
from app.idcheck import normalize_id, is_valid_israeli_id
from app.store import (find_student, distribution_for, record_distribution,
                       all_distributions, all_students_status, reset_distributions,
                       compute_stats, roster_count)
from app import roster as roster_mod


def admin_required(f):
    @wraps(f)
    @login_required
    def wrapper(*args, **kwargs):
        if not getattr(current_user, 'is_admin', False):
            if request.accept_mimetypes.accept_json and not request.accept_mimetypes.accept_html:
                return jsonify({'error': 'אין לך הרשאה לבצע פעולה זו.'}), 403
            flash('אין לך הרשאה לגשת לעמוד זה.')
            return redirect(url_for('main.status'))
        return f(*args, **kwargs)
    return wrapper


# ---------------------------------------------------------------------------
# Health (§6, §8) — public, fast, side-effect-free
# ---------------------------------------------------------------------------
@bp.route('/health')
def health():
    return Response('ok', mimetype='text/plain')


@bp.route('/')
@bp.route('/index')
@login_required
def index():
    return redirect(url_for('main.receive_books'))


# ---------------------------------------------------------------------------
# Live ID validation (HTMX) — server is the source of truth for Luhn (§5.2)
# ---------------------------------------------------------------------------
@bp.route('/validate-id')
@login_required
def validate_id():
    raw = request.args.get('student_id', '')
    nid = normalize_id(raw)
    if not raw.strip():
        return ''
    if is_valid_israeli_id(nid):
        return '<span class="text-success">✓ תעודת זהות תקינה</span>'
    return '<span class="text-danger">✗ מספר תעודת הזהות אינו תקין</span>'


# ---------------------------------------------------------------------------
# Receive books — two-step lookup + confirm (§3.2)
# ---------------------------------------------------------------------------
@bp.route('/receive-books', methods=['GET', 'POST'])
@login_required
def receive_books():
    if request.method == 'POST':
        student_id = normalize_id(request.form.get('student_id', ''))

        # Server-side ID validation (§5.2) for both steps.
        if not is_valid_israeli_id(student_id):
            flash('מספר תעודת הזהות אינו תקין.')
            return redirect(url_for('main.receive_books'))

        if 'confirm' not in request.form:
            # Step 1 — lookup
            parsed = normalize_form_grade(request.form.get('grade'),
                                          request.form.get('class_num'))
            if parsed is None:
                flash('יש לבחור שכבה וכיתה תקינים.')
                return redirect(url_for('main.receive_books'))
            grade_level, class_num = parsed

            student = find_student(student_id, grade_level, class_num)
            if not student:
                flash(f'תלמיד {student_id} לא נמצא. אנא בדוק את הפרטים ונסה שוב.')
                return redirect(url_for('main.receive_books'))

            existing = distribution_for(student_id)
            if existing:
                flash(f'התלמיד {student_id} כבר קיבל ספרים. הושאל ע״י {existing.receiver}.')
                return redirect(url_for('main.receive_books'))

            return render_template('main/receive_books.html', student=student,
                                   stats=compute_stats())

        # Step 2 — confirm
        receiver = (request.form.get('receiver_name') or '').strip()
        words = [w for w in receiver.split() if w]
        if len(words) < 2 or any(len(w) < 2 for w in words):
            flash('שם המקבל חייב לכלול לפחות שתי מילים, כל אחת באורך שתי אותיות לפחות.')
            return redirect(url_for('main.receive_books'))

        # Re-resolve the student from the roster to snapshot grade/class safely.
        parsed = normalize_form_grade(request.form.get('grade'),
                                      request.form.get('class_num'))
        student = find_student(student_id, *parsed) if parsed else None
        if not student:
            flash('פרטי התלמיד אינם תקינים. נסה שוב.')
            return redirect(url_for('main.receive_books'))

        ok, existing_receiver = record_distribution(student, receiver, current_user.username)
        if not ok:
            flash(f'התלמיד {student_id} כבר קיבל ספרים. הושאל ע״י {existing_receiver}.')
            return redirect(url_for('main.receive_books'))

        flash('הספרים הושאלו בהצלחה!')
        return redirect(url_for('main.receive_books'))

    return render_template('main/receive_books.html', student=None, stats=compute_stats())


# ---------------------------------------------------------------------------
# Status (§3.3)
# ---------------------------------------------------------------------------
@bp.route('/status')
@login_required
def status():
    students = all_students_status()
    return render_template('main/status.html', students=students,
                           stats=compute_stats())


@bp.route('/status/download')
@login_required
def status_download():
    """Server-side CSV export: Hebrew headers, BOM, quoted, IDs as text (§3.3)."""
    import csv
    import io
    from datetime import datetime
    from app.store import export_rows

    header, rows = export_rows()
    buf = io.StringIO()
    writer = csv.writer(buf, quoting=csv.QUOTE_ALL)
    writer.writerow(header)
    for r in rows:
        # Prefix IDs with a tab-safe guard so Excel keeps leading zeros as text.
        writer.writerow(['="' + str(r[0]) + '"'] + list(r[1:]))
    content = '﻿' + buf.getvalue()
    today = datetime.now().strftime('%Y-%m-%d')
    return Response(
        content, mimetype='text/csv; charset=utf-8',
        headers={'Content-Disposition':
                 f'attachment; filename=distribution-status_{today}.csv'},
    )


# ---------------------------------------------------------------------------
# Admin: reset distributions (§3.4)
# ---------------------------------------------------------------------------
@bp.route('/reset', methods=['POST'])
@admin_required
def reset():
    reset_distributions()
    flash('כל רשומות ההשאלה אופסו בהצלחה.')
    return redirect(url_for('main.status'))


# ---------------------------------------------------------------------------
# Admin: roster upload — stage → preview → confirm + re-auth (§3.6)
# ---------------------------------------------------------------------------
@bp.route('/upload-roster', methods=['GET', 'POST'])
@admin_required
def upload_roster():
    if request.method == 'GET':
        return render_template('main/upload_roster.html', stage='upload',
                               current_count=roster_count())

    action = request.form.get('action', 'stage')

    if action == 'stage':
        file = request.files.get('roster')
        if not file or not file.filename:
            flash('יש לבחור קובץ Excel (xlsx).')
            return redirect(url_for('main.upload_roster'))
        if not file.filename.lower().endswith('.xlsx'):
            flash('הקובץ חייב להיות בפורמט xlsx.')
            return redirect(url_for('main.upload_roster'))

        token = secure_filename(f'roster_{current_user.id}.xlsx')
        tmp_path = os.path.join(current_app.config['TMP_DIR'], token)
        file.save(tmp_path)

        try:
            students, warnings = roster_mod.parse_roster(tmp_path)
        except roster_mod.RosterError as exc:
            os.remove(tmp_path)
            flash(f'הקובץ נדחה: {exc}')
            return redirect(url_for('main.upload_roster'))

        orphans = roster_mod.orphaned_distribution_ids([s['student_id'] for s in students])
        return render_template('main/upload_roster.html', stage='preview',
                               token=token, new_count=len(students),
                               current_count=roster_count(), warnings=warnings,
                               orphans=orphans)

    if action == 'confirm':
        token = secure_filename(request.form.get('token', ''))
        password = request.form.get('password', '')
        authorized = request.form.get('authorize') == 'yes'
        tmp_path = os.path.join(current_app.config['TMP_DIR'], token)

        if not token or not os.path.exists(tmp_path):
            flash('פג תוקף ההעלאה. נסה שוב.')
            return redirect(url_for('main.upload_roster'))
        if not authorized:
            flash('יש לאשר במפורש את החלפת הרשימה.')
            return redirect(url_for('main.upload_roster'))
        if not current_user.verify_password(password):
            flash('סיסמה שגויה. ההחלפה בוטלה.')
            return redirect(url_for('main.upload_roster'))

        try:
            students, _ = roster_mod.parse_roster(tmp_path)
            count = roster_mod.replace_roster(students)
        except roster_mod.RosterError as exc:
            flash(f'הקובץ נדחה: {exc}')
            return redirect(url_for('main.upload_roster'))
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

        flash(f'רשימת התלמידים הוחלפה בהצלחה ({count} תלמידים).')
        return redirect(url_for('main.upload_roster'))

    return redirect(url_for('main.upload_roster'))


# ---------------------------------------------------------------------------
# Admin: distributions maintenance replace (§3.5)
# ---------------------------------------------------------------------------
def _strip_excel_guard(value):
    """Undo the ="..." text guard added by the export so IDs round-trip."""
    v = (value or '').strip()
    if v.startswith('="') and v.endswith('"'):
        v = v[2:-1]
    return v


@bp.route('/upload-distributions', methods=['GET', 'POST'])
@admin_required
def upload_distributions():
    if request.method == 'GET':
        return render_template('main/upload_distributions.html')

    import csv
    import io
    from app.grades import LETTER_TO_GRADE
    from app.store import replace_distributions

    if not request.form.get('authorize') == 'yes':
        flash('יש לאשר במפורש את החלפת רשומות ההשאלה.')
        return redirect(url_for('main.upload_distributions'))
    if not current_user.verify_password(request.form.get('password', '')):
        flash('סיסמה שגויה. ההחלפה בוטלה.')
        return redirect(url_for('main.upload_distributions'))

    file = request.files.get('csv')
    if not file or not file.filename:
        flash('יש לבחור קובץ CSV.')
        return redirect(url_for('main.upload_distributions'))

    try:
        text = file.read().decode('utf-8-sig')
    except UnicodeDecodeError:
        flash('לא ניתן לקרוא את הקובץ. נדרש קידוד UTF-8.')
        return redirect(url_for('main.upload_distributions'))

    reader = csv.reader(io.StringIO(text))
    try:
        header = [h.strip() for h in next(reader)]
    except StopIteration:
        flash('הקובץ ריק.')
        return redirect(url_for('main.upload_distributions'))

    expected = ['תעודת זהות', 'שם תלמיד', 'מקבל', 'זמן קבלה']
    if header[:4] != expected:
        flash('כותרות העמודות אינן תקינות. נדרשות לפחות: ' + ', '.join(expected))
        return redirect(url_for('main.upload_distributions'))

    records = []
    for row in reader:
        if not row or all(c.strip() == '' for c in row):
            continue
        row = (row + [''] * 7)[:7]
        student_id = normalize_id(_strip_excel_guard(row[0]))
        grade = LETTER_TO_GRADE.get((row[4] or '').strip(), 0)
        try:
            class_num = int(row[5]) if str(row[5]).strip() else 0
        except ValueError:
            class_num = 0
        records.append({
            'student_id': student_id,
            'student_name': row[1].strip(),
            'receiver': row[2].strip(),
            'created_at': row[3].strip(),
            'grade': grade,
            'class_num': class_num,
            'recorded_by': row[6].strip() or None,
        })

    count = replace_distributions(records)
    flash(f'רשומות ההשאלה הוחלפו בהצלחה ({count} רשומות).')
    return redirect(url_for('main.status'))


# ---------------------------------------------------------------------------
# Admin: school branding settings (§3.7)
# ---------------------------------------------------------------------------
@bp.route('/settings', methods=['GET', 'POST'])
@admin_required
def settings():
    if request.method == 'POST':
        name = (request.form.get('school_name') or '').strip()
        if name:
            set_setting('school_name', name)

        logo_file = request.files.get('logo')
        if logo_file and logo_file.filename:
            ext = logo_file.filename.rsplit('.', 1)[-1].lower()
            if ext not in current_app.config['ALLOWED_LOGO_EXTENSIONS']:
                flash('סוג קובץ התמונה אינו נתמך.')
                return redirect(url_for('main.settings'))
            mimetype = logo_file.mimetype or f'image/{"jpeg" if ext == "jpg" else ext}'
            set_logo(logo_file.read(), mimetype)

        flash('ההגדרות נשמרו.')
        return redirect(url_for('main.settings'))

    return render_template('main/settings.html',
                           current_name=get_setting('school_name') or
                           current_app.config['DEFAULT_SCHOOL_NAME'])


@bp.route('/logo')
def logo():
    """Serve the current header logo (DB asset or bundled default)."""
    stored = get_logo()
    if stored:
        content, mimetype = stored
        return Response(content, mimetype=mimetype)
    return send_file(current_app.config['DEFAULT_LOGO'])


# ---------------------------------------------------------------------------
# Admin: user management (§7)
# ---------------------------------------------------------------------------
@bp.route('/users', methods=['GET', 'POST'])
@admin_required
def users():
    if request.method == 'POST':
        action = request.form.get('action')

        if action == 'create':
            username = (request.form.get('username') or '').strip()
            password = request.form.get('password') or ''
            is_admin = request.form.get('is_admin') == 'yes'
            if not username or not password:
                flash('יש להזין שם משתמש וסיסמה.')
            elif User.create(username, password, is_admin) is None:
                flash('שם המשתמש כבר תפוס.')
            else:
                flash(f'המשתמש {username} נוצר.')

        elif action == 'delete':
            target = User.get_by_id(request.form.get('user_id'))
            if target is None:
                flash('משתמש לא נמצא.')
            elif target.is_admin and admin_count() <= 1:
                flash('לא ניתן למחוק את מנהל המערכת האחרון.')
            else:
                target.delete()
                flash('המשתמש נמחק.')

        elif action == 'toggle_admin':
            target = User.get_by_id(request.form.get('user_id'))
            if target is None:
                flash('משתמש לא נמצא.')
            elif target.is_admin and admin_count() <= 1:
                flash('חייב להישאר לפחות מנהל מערכת אחד.')
            else:
                target.set_admin(not target.is_admin)
                flash('הרשאות המשתמש עודכנו.')

        elif action == 'reset_password':
            target = User.get_by_id(request.form.get('user_id'))
            password = request.form.get('password') or ''
            if target is None or not password:
                flash('נדרשים משתמש וסיסמה חדשה.')
            else:
                target.set_password(password)
                flash('הסיסמה אופסה.')

        return redirect(url_for('main.users'))

    return render_template('main/users.html', users=User.all())
