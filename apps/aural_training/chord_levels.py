"""
Chords (Hear it) levels: name a chord by what it does in a major key.

Each level adds chords: I, IV and V first, then VI, II and the dominant 7th
(agreed 9 Dec 2026). Roman numerals are capitals throughout, minor chords included. Like Intervals, each level has unscored practice and a
scored test of 10 questions (8 to pass), at least 3 of each new chord. A passed
level asks for a re-test once RETEST_AFTER_DAYS have gone by: a prompt, not a lock.

Level results are SkillProgress rows 'chord.level1' ... 'chord.level4'.
The chord keys match static/js/aural/chord-core.js.
"""
from datetime import timedelta

from django.utils import timezone

from .interval_levels import RETEST_AFTER_DAYS, TEST_LENGTH, TEST_MIN_EACH_NEW, TEST_PASS_SCORE  # noqa: F401

# The chord(s) each level adds, level 1 first.
NEW_CHORDS = [
    ['I', 'IV', 'V'],
    ['VI'],
    ['II'],
    ['V7'],
]
LEVEL_COUNT = len(NEW_CHORDS)

# Roman numeral and the chord's name, for teachers and labels.
CHORD_NAMES = {
    'I': 'I (tonic)',
    'II': 'II (supertonic)',
    'IV': 'IV (subdominant)',
    'V': 'V (dominant)',
    'V7': 'V7 (dominant 7th)',
    'VI': 'VI (submediant)',
}


def skill_name(n):
    return f'chord.level{n}'


def level_chords(n):
    """All the chords in level n (1-based): everything up to and including its new ones."""
    return [c for new in NEW_CHORDS[:n] for c in new]


def level_label(n):
    names = ', '.join(CHORD_NAMES[c] for c in NEW_CHORDS[n - 1])
    return names if n == 1 else f'adds {names}'


def level_rows(skills, now=None):
    """
    One dict per level for a learner.
      skills: {skill name: SkillProgress} for the learner's 'chord.' skills.
    """
    now = now or timezone.now()
    rows = []
    for n in range(1, LEVEL_COUNT + 1):
        record = skills.get(skill_name(n))
        passed = bool(record and record.passed)
        passed_at = record.passed_at if passed else None
        rows.append({
            'n': n,
            'skill': skill_name(n),
            'new_chords': NEW_CHORDS[n - 1],
            'chords': level_chords(n),
            'label': level_label(n),
            'passed': passed,
            'best_score': record.best_score if record and record.max_score else None,
            'max_score': record.max_score if record and record.max_score else None,
            'attempts': record.attempts if record else 0,
            'passed_at': passed_at,
            'last_practised': record.last_practised_at if record else None,
            'retest_due': bool(passed and passed_at and now - passed_at >= timedelta(days=RETEST_AFTER_DAYS)),
        })
    # Open: level 1, passed levels, any level up to the one after the highest
    # passed (so resetting one level doesn't lock those after it), and any
    # level already tested. Current: the first level not passed.
    current = next((r['n'] for r in rows if not r['passed']), LEVEL_COUNT)
    highest_passed = max((r['n'] for r in rows if r['passed']), default=0)
    for r in rows:
        r['open'] = r['passed'] or r['n'] <= max(current, highest_passed + 1) or r['attempts'] > 0
        r['current'] = r['n'] == current
    return rows


def learner_chord_rows(student, child_profile=None, now=None):
    from .models import SkillProgress

    skills = {s.skill: s for s in SkillProgress.objects.filter(
        student=student, child_profile=child_profile, skill__startswith='chord.',
    )}
    return level_rows(skills, now)


def current_level(rows):
    return next(r['n'] for r in rows if r['current'])


def rows_for_page(rows):
    """The rows as JSON-friendly dicts for the Chords page."""
    return [
        {k: (v.isoformat() if hasattr(v, 'isoformat') else v) for k, v in r.items() if k != 'last_practised'}
        for r in rows
    ]
