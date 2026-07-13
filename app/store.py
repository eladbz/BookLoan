"""Student lookup, distribution recording, and statistics (§3.2, §3.2.1, §3.3)."""
from datetime import datetime

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app import db
from app.models import Student, Distribution
from app.grades import GRADES_ORDERED, grade_str, letter


def find_student(student_id, grade_level, class_num):
    """Find one roster student by (id, grade, class). Returns a dict or None."""
    s = Student.query.filter_by(
        student_id=student_id, grade=grade_level, class_num=class_num
    ).first()
    if s is None:
        return None
    return {
        'id': s.student_id,
        'name': s.name,
        'grade': s.grade,
        'class_num': s.class_num,
        'grade_str': grade_str(s.grade, s.class_num),
    }


def distribution_for(student_id):
    """Return the existing distribution for a student, or None."""
    return Distribution.query.filter_by(student_id=student_id).first()


def record_distribution(student, receiver, recorded_by):
    """Insert a distribution with a grade/class snapshot (§4.3).

    Returns (True, None), or (False, existing_receiver) if the student already
    has one (uniqueness enforced at the storage layer).
    """
    dist = Distribution(
        student_id=student['id'], student_name=student['name'], receiver=receiver,
        grade=student['grade'], class_num=student['class_num'],
        recorded_by=recorded_by,
        created_at=datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    )
    db.session.add(dist)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        existing = distribution_for(student['id'])
        return False, (existing.receiver if existing else '')
    return True, None


def all_distributions():
    """All distributions, newest first, with English keys for the status view."""
    rows = Distribution.query.order_by(Distribution.created_at.desc()).all()
    return [{
        'student_id': r.student_id,
        'student_name': r.student_name,
        'receiver': r.receiver,
        'grade_str': grade_str(r.grade, r.class_num),
        'date': r.created_at,
    } for r in rows]


def all_students_status():
    """Every roster student with whether they've received books yet (§3.3).

    Received students keep their distribution's receiver/date; the rest show
    blanks. Ordered by grade, then class, then name so the roster reads top-down.
    """
    dist_by_id = {d.student_id: d for d in Distribution.query.all()}
    students = Student.query.order_by(
        Student.grade, Student.class_num, Student.name
    ).all()
    return [{
        'student_id': s.student_id,
        'student_name': s.name,
        'grade_str': grade_str(s.grade, s.class_num),
        'received': s.student_id in dist_by_id,
        'receiver': dist_by_id[s.student_id].receiver if s.student_id in dist_by_id else '',
        'date': dist_by_id[s.student_id].created_at if s.student_id in dist_by_id else '',
    } for s in students]


def reset_distributions():
    Distribution.query.delete()
    db.session.commit()


def export_rows():
    """Header + row tuples for the CSV export / maintenance round-trip (§3.3, §3.5)."""
    rows = Distribution.query.order_by(Distribution.created_at.desc()).all()
    header = ['תעודת זהות', 'שם תלמיד', 'מקבל', 'זמן קבלה', 'שכבה', 'כיתה', 'נרשם ע״י']
    out = [[
        r.student_id, r.student_name, r.receiver, r.created_at,
        letter(r.grade), r.class_num, r.recorded_by or '',
    ] for r in rows]
    return header, out


def replace_distributions(records):
    """Atomically replace all distributions with `records` (§3.5)."""
    try:
        Distribution.query.delete()
        db.session.bulk_insert_mappings(Distribution, records)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return len(records)


def compute_stats():
    """Per-grade received/total/percent plus a grand total (§3.2.1).

    Numerator = distribution grade snapshots. Denominator = current roster.
    """
    received = dict(db.session.query(Distribution.grade, func.count())
                    .group_by(Distribution.grade).all())
    roster = dict(db.session.query(Student.grade, func.count())
                  .group_by(Student.grade).all())

    def pct(n, d):
        return round(100 * n / d) if d else 0

    per_grade = [{
        'letter': lett,
        'received': received.get(level, 0),
        'total': roster.get(level, 0),
        'percent': pct(received.get(level, 0), roster.get(level, 0)),
    } for level, lett in GRADES_ORDERED]

    total_received = sum(received.values())
    total_roster = sum(roster.values())
    return {
        'per_grade': per_grade,
        'total_received': total_received,
        'total_roster': total_roster,
        'total_percent': pct(total_received, total_roster),
    }


def roster_count():
    return Student.query.count()
