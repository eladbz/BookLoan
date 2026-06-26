"""Student roster Excel (.xlsx) import — §3.6, §4.1.

Parses the school's workbook as-is (first worksheet, Hebrew header
`ת.ז תלמיד, שם תלמיד, שכבה`). Structural problems block the import; per-row
problems (bad Luhn ID, unparseable grade) are non-blocking warnings.
"""
from openpyxl import load_workbook

from app import db
from app.models import Student, Distribution
from app.grades import parse_class_cell
from app.idcheck import normalize_id, is_valid_israeli_id

EXPECTED_HEADER = ['ת.ז תלמיד', 'שם תלמיד', 'שכבה']


class RosterError(Exception):
    """A blocking error: the file is not a usable roster."""


def parse_roster(path):
    """Parse the workbook at `path`.

    Returns (students, warnings). Raises RosterError for blocking problems.
    """
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise RosterError('הקובץ אינו קובץ Excel תקין (xlsx).') from exc

    ws = wb.active
    rows = ws.iter_rows(values_only=True)

    try:
        header = next(rows)
    except StopIteration:
        raise RosterError('הקובץ ריק.')

    normalized = [str(c).strip() if c is not None else '' for c in header[:3]]
    if normalized != EXPECTED_HEADER:
        raise RosterError(
            'כותרות העמודות אינן תקינות. נדרשות העמודות: ' + ', '.join(EXPECTED_HEADER)
        )

    students = []
    warnings = []
    seen = set()
    for idx, row in enumerate(rows, start=2):
        if row is None or all(c is None or str(c).strip() == '' for c in row[:3]):
            continue
        raw_id, raw_name, raw_class = (tuple(row) + (None, None, None))[:3]

        student_id = normalize_id(raw_id)
        name = str(raw_name).strip() if raw_name is not None else ''

        if not student_id:
            warnings.append(f'שורה {idx}: תעודת זהות חסרה — הדילוג על השורה.')
            continue
        if not name:
            warnings.append(f'שורה {idx}: שם תלמיד חסר.')

        parsed = parse_class_cell(raw_class)
        if parsed is None:
            warnings.append(f'שורה {idx}: לא ניתן לפענח את השכבה ("{raw_class}") — הדילוג על השורה.')
            continue
        grade, class_num = parsed

        if not is_valid_israeli_id(student_id):
            warnings.append(f'שורה {idx}: תעודת הזהות {student_id} אינה עוברת בדיקת ספרה ביקורת.')

        if student_id in seen:
            warnings.append(f'שורה {idx}: תעודת זהות כפולה {student_id} — נשמר המופע האחרון.')
        seen.add(student_id)

        students.append({
            'student_id': student_id, 'name': name,
            'grade': grade, 'class_num': class_num,
        })

    wb.close()
    if not students:
        raise RosterError('לא נמצאו תלמידים תקינים בקובץ.')

    # De-duplicate keeping the last occurrence (the PK is student_id).
    deduped = {s['student_id']: s for s in students}
    return list(deduped.values()), warnings


def replace_roster(students):
    """Atomically replace the entire roster with `students` (full overwrite)."""
    try:
        Student.query.delete()
        db.session.bulk_insert_mappings(Student, students)
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise
    return len(students)


def orphaned_distribution_ids(new_student_ids):
    """IDs in distributions that are absent from the supplied roster (§3.6)."""
    new_set = set(new_student_ids)
    rows = Distribution.query.with_entities(
        Distribution.student_id, Distribution.student_name).all()
    return [(sid, name) for sid, name in rows if sid not in new_set]
