"""Grade mapping — §5.1.

Canonical representation used everywhere inside the app: the real grade level
1..6, with class_num == 0 meaning "no class" (only 1st grade / א).

Three encodings exist at the edges:
  - Hebrew letters א..ו for display (1->א .. 6->ו).
  - The roster file's `שכבה` number, which is OFFSET: stored 1..5 == grades 2..6,
    and stored 7 (class 0) == grade 1 (first-graders have no class).
  - The lookup form dropdown, which sends the real grade level 1..6 directly.
"""

# Real grade level -> Hebrew letter
GRADE_LETTERS = {1: 'א', 2: 'ב', 3: 'ג', 4: 'ד', 5: 'ה', 6: 'ו'}
# Hebrew letter -> real grade level (reverse, for CSV re-import)
LETTER_TO_GRADE = {v: k for k, v in GRADE_LETTERS.items()}

# Ordered list of (level, letter) for iterating the stats panel א -> ו.
GRADES_ORDERED = [(level, GRADE_LETTERS[level]) for level in range(1, 7)]

FIRST_GRADE = 1  # the class-less grade (א)


def letter(grade_level: int) -> str:
    return GRADE_LETTERS.get(grade_level, '')


def grade_str(grade_level: int, class_num: int) -> str:
    """Display string for a student's grade+class, e.g. "ב'2", or just "א"."""
    if grade_level == FIRST_GRADE:
        return letter(FIRST_GRADE)
    return f"{letter(grade_level)}'{class_num}"


def stored_to_level(stored_grade: int):
    """Roster `שכבה` grade number -> canonical real grade level (or None)."""
    if stored_grade == 7:
        return 1
    if 1 <= stored_grade <= 5:
        return stored_grade + 1
    return None


def parse_class_cell(cell):
    """Parse a roster `שכבה` cell ("4  3 ", "7  0", etc.) into (level, class_num).

    Handles irregular/leading/trailing whitespace (§4.1). Returns None if the
    cell can't be parsed into a known grade.
    """
    if cell is None:
        return None
    parts = str(cell).strip().split()
    if not parts:
        return None
    try:
        stored_grade = int(parts[0])
        class_num = int(parts[1]) if len(parts) > 1 else 0
    except (ValueError, IndexError):
        return None
    level = stored_to_level(stored_grade)
    if level is None:
        return None
    if level == FIRST_GRADE:
        class_num = 0  # 1st grade is always class-less
    return level, class_num


def normalize_form_grade(grade_value, class_value):
    """Lookup form input -> (level, class_num) for matching the roster.

    The dropdown sends the real grade level 1..6. For 1st grade (א) the class is
    forced to 0 and any submitted class is ignored. Returns None on bad input.
    """
    try:
        level = int(grade_value)
    except (TypeError, ValueError):
        return None
    if level not in GRADE_LETTERS:
        return None
    if level == FIRST_GRADE:
        return level, 0
    try:
        class_num = int(class_value)
    except (TypeError, ValueError):
        return None
    return level, class_num
