"""
Chords (Hear it) levels: name a chord by what it does in a major key.

Each level adds chords: I, IV and V first, then VI, II and the dominant 7th
(agreed 9 Dec 2026). Roman numerals are capitals throughout, minor chords included. Like Intervals, each level has unscored practice and a
scored test of 10 questions (8 to pass), at least 3 of each new chord. A passed
level asks for a re-test once RETEST_AFTER_DAYS have gone by: a prompt, not a lock.

Level results are SkillProgress rows 'chord.level1' ... 'chord.level4'.
The chord keys match static/js/aural/chord-core.js.

Stage 2 (agreed 9 Dec 2026): inversions in a major key with figured bass
(Ia 5/3, Ib 6/3, Ic 6/4), in rows 'chord.s2.level1' ... Its levels list all
their chords (level 3 is a different kind of question: which chord comes
before V-I, where Ic lives), so they aren't simply cumulative.

Stage 2 levels 5-8 (agreed 10 Dec 2026): minor keys in root position, la-based
solfa: I and V, then IV, VI and V7. Ids start with m (mI, mV ...), as in
chord-core.js; their numerals are the same as in major.

Stage 2 levels 9-13 (agreed 10 Dec 2026): minor inversions, as in major (V
before IV), then Ic and IIb before V-I. Labels show figures only.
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

# Stage 2: (new chords, all the level's chords), level 1 first.
STAGE2_LEVELS = [
    (['Ia', 'Ib'], ['Ia', 'Ib']),
    (['Va', 'Vb'], ['Ia', 'Ib', 'Va', 'Vb']),
    (['IVa', 'IVb'], ['Ia', 'Ib', 'IVa', 'IVb', 'Va', 'Vb']),
    (['Ic'], ['Ia', 'Ib', 'Ic', 'IVa', 'IVb']),
    # Minor keys, root position.
    (['mI', 'mV'], ['mI', 'mV']),
    (['mIV'], ['mI', 'mIV', 'mV']),
    (['mVI'], ['mI', 'mIV', 'mV', 'mVI']),
    (['mV7'], ['mI', 'mIV', 'mV', 'mV7', 'mVI']),
    # Minor inversions.
    (['mIa', 'mIb'], ['mIa', 'mIb']),
    (['mVa', 'mVb'], ['mIa', 'mIb', 'mVa', 'mVb']),
    (['mIVa', 'mIVb'], ['mIa', 'mIb', 'mIVa', 'mIVb', 'mVa', 'mVb']),
    (['mIc'], ['mIa', 'mIb', 'mIc', 'mIVa', 'mIVb']),
    (['mIIb'], ['mIa', 'mIb', 'mIc', 'mIIb', 'mIVa', 'mIVb']),
]
STAGE2_COUNT = len(STAGE2_LEVELS)

# Roman numeral and the chord's name, for teachers and labels.
CHORD_NAMES = {
    'I': 'I (tonic)',
    'II': 'II (supertonic)',
    'IV': 'IV (subdominant)',
    'V': 'V (dominant)',
    'V7': 'V7 (dominant 7th)',
    'VI': 'VI (submediant)',
    'Ia': 'Ia (5/3)',
    'Ib': 'Ib (6/3)',
    'Ic': 'Ic (cadential 6/4, before V-I)',
    'IVa': 'IVa (5/3)',
    'IVb': 'IVb (6/3)',
    'Va': 'Va (5/3)',
    'Vb': 'Vb (6/3)',
    # Minor keys (shown after "Minor keys:").
    'mI': 'I (tonic, minor chord)',
    'mIV': 'IV (subdominant, minor chord)',
    'mV': 'V (dominant, major chord)',
    'mV7': 'V7 (dominant 7th)',
    'mVI': 'VI (submediant, major chord)',
    'mIa': 'Ia (5/3)',
    'mIb': 'Ib (6/3)',
    'mIc': 'Ic (cadential 6/4, before V-I)',
    'mIVa': 'IVa (5/3)',
    'mIVb': 'IVb (6/3)',
    'mVa': 'Va (5/3)',
    'mVb': 'Vb (6/3)',
    'mIIb': 'IIb (6/3, before V-I)',
}

MINOR_FIRST_LEVEL = 5   # Stage 2: the first minor-key level
# Stage 2: where each group of levels starts, and its prefix.
STAGE2_GROUPS = {5: 'minor keys', 9: 'minor inversions'}


def level_count(stage=1):
    return STAGE2_COUNT if stage == 2 else LEVEL_COUNT


def skill_name(n, stage=1):
    return f'chord.s2.level{n}' if stage == 2 else f'chord.level{n}'


def new_chords(n, stage=1):
    return STAGE2_LEVELS[n - 1][0] if stage == 2 else NEW_CHORDS[n - 1]


def level_chords(n, stage=1):
    """All the chords in level n (1-based): Stage 1 has everything up to and including its new ones."""
    if stage == 2:
        return STAGE2_LEVELS[n - 1][1]
    return [c for new in NEW_CHORDS[:n] for c in new]


def level_label(n, stage=1):
    names = ', '.join(CHORD_NAMES[c] for c in new_chords(n, stage))
    if stage == 2 and n >= MINOR_FIRST_LEVEL:
        start = max(g for g in STAGE2_GROUPS if g <= n)
        return f"{STAGE2_GROUPS[start]}: {names if n == start else 'adds ' + names}"
    return names if n == 1 else f'adds {names}'


def level_rows(skills, now=None, stage=1, open_all=False):
    """
    One dict per level for a learner, for Stage 1 or Stage 2.
      skills: {skill name: SkillProgress} for the learner's 'chord.' skills.
      open_all: every level open (teacher preview).
    """
    now = now or timezone.now()
    rows = []
    count = level_count(stage)
    for n in range(1, count + 1):
        record = skills.get(skill_name(n, stage))
        passed = bool(record and record.passed)
        passed_at = record.passed_at if passed else None
        rows.append({
            'n': n,
            'skill': skill_name(n, stage),
            'stage': stage,
            'new_chords': new_chords(n, stage),
            'chords': level_chords(n, stage),
            'label': level_label(n, stage),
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
    current = next((r['n'] for r in rows if not r['passed']), count)
    highest_passed = max((r['n'] for r in rows if r['passed']), default=0)
    for r in rows:
        r['open'] = open_all or r['passed'] or r['n'] <= max(current, highest_passed + 1) or r['attempts'] > 0
        r['current'] = r['n'] == current
    return rows


def learner_chord_rows(student, child_profile=None, now=None, stage=1, open_all=False):
    from .models import SkillProgress

    skills = {s.skill: s for s in SkillProgress.objects.filter(
        student=student, child_profile=child_profile, skill__startswith='chord.',
    )}
    return level_rows(skills, now, stage, open_all)


def current_level(rows):
    return next(r['n'] for r in rows if r['current'])


def rows_for_page(rows):
    """The rows as JSON-friendly dicts for the Chords page."""
    return [
        {k: (v.isoformat() if hasattr(v, 'isoformat') else v) for k, v in r.items() if k != 'last_practised'}
        for r in rows
    ]
