"""
Memory Trainer services: queueing imports, part names, and file clean-up.
Views stay thin; the Celery tasks do the slow work.
"""
import logging
import os
import re

from django.db import transaction

from .models import MemoryPart, MemoryPiece

logger = logging.getLogger(__name__)


def request_import(piece):
    """Mark the piece as processing and run the import after this transaction."""
    from .tasks import import_piece

    MemoryPiece.objects.filter(pk=piece.pk).update(status=MemoryPiece.Status.PROCESSING)
    piece.status = MemoryPiece.Status.PROCESSING
    pk = str(piece.pk)
    transaction.on_commit(lambda: import_piece.delay(pk))


def request_part_processing(part):
    from .tasks import process_part

    pk = part.pk
    MemoryPiece.objects.filter(pk=part.piece_id).update(status=MemoryPiece.Status.PROCESSING)
    transaction.on_commit(lambda: process_part.delay(pk))


def delete_files_on_commit(fieldfiles):
    """Delete stored files once the surrounding transaction has committed."""
    targets = [(f.storage, f.name) for f in fieldfiles if f and f.name]
    if not targets:
        return

    def _delete():
        for storage, name in targets:
            try:
                storage.delete(name)
            except OSError:
                logger.warning("Could not delete Memory Trainer file %s", name)

    transaction.on_commit(_delete)


def part_name_from_filename(filename):
    """'Memoriser Test 01 Alto Recorder.aiff' -> 'Alto Recorder'.

    Sibelius names exported parts '<title> NN <instrument>', and a combined
    piano part '<title> 02 Piano 03 Piano'.
    """
    stem = os.path.splitext(os.path.basename(filename))[0].strip()
    chunks = re.split(r'(?:^|\s+)\d{2}\s+', stem)
    names = []
    for chunk in (chunks[1:] if len(chunks) > 1 else chunks):
        chunk = chunk.strip()
        if chunk and chunk not in names:
            names.append(chunk)
    return ' + '.join(names)[:100] or 'Part'


def guess_role(name, piece):
    lower = name.lower()
    taken = set(piece.parts.values_list('role', flat=True))
    if any(h in lower for h in ('wood block', 'woodblock', 'click', 'metronome')) and 'click' not in taken:
        return MemoryPart.Role.CLICK
    if any(h in lower for h in ('recorder', 'flute', 'flauto')) and 'pupil' not in taken:
        return MemoryPart.Role.PUPIL
    return MemoryPart.Role.ACCOMPANIMENT


# ---------------------------------------------------------------------------
# Assignments and runs (milestone 4)
# ---------------------------------------------------------------------------

def pupil_choices(teacher):
    """Pupils the teacher can assign to: [(key, label)], key 'user_<id>' or 'child_<uuid>'.

    Only pupils with an accepted, non-deleted lesson with this teacher (as for
    practice clips). A guardian's lessons cover their children.
    """
    from django.contrib.auth import get_user_model
    from lessons.models import Lesson

    student_ids = (Lesson.objects.filter(teacher=teacher, approved_status=Lesson.ApprovalStatus.ACCEPTED,
                                         is_deleted=False)
                   .values_list('student_id', flat=True).distinct())
    choices = []
    users = get_user_model().objects.filter(id__in=student_ids).select_related('profile')
    for user in users:
        profile = getattr(user, 'profile', None)
        name = (getattr(profile, 'full_name', '') or user.get_full_name() or user.username)
        children = list(user.children.all()) if getattr(profile, 'is_guardian', False) else []
        if children:
            for child in children:
                choices.append((f'child_{child.id}', f'{child.full_name} ({name})'))
        else:
            choices.append((f'user_{user.id}', name))
    return sorted(choices, key=lambda c: c[1].lower())


def parse_pupil_key(teacher, key):
    """(student, child_profile) for a key from pupil_choices, or None if not allowed."""
    if key not in {k for k, _ in pupil_choices(teacher)}:
        return None
    from django.contrib.auth import get_user_model
    from apps.accounts.models import ChildProfile
    if key.startswith('child_'):
        child = ChildProfile.objects.select_related('guardian').get(id=key[len('child_'):])
        return child.guardian, child
    return get_user_model().objects.get(id=int(key[len('user_'):])), None


def is_playable(piece):
    """Pupils can practise once the piece has been read and the pupil's part is ready."""
    return bool(piece.structure) and piece.parts.filter(
        role=MemoryPart.Role.PUPIL, status=MemoryPart.Status.READY).exists()


def ready_parts(piece):
    return [p for p in piece.parts.all() if p.status == MemoryPart.Status.READY and p.audio_file]


@transaction.atomic
def set_stage(assignment, *, stage=None, settings=None, by='teacher', reason='teacher'):
    """Move to a named stage, or to free settings (R16), and record it."""
    from .models import MemoryStageChange
    from .runplan import STAGES, clean_settings, matching_stage

    from_stage = None if assignment.custom_settings else assignment.stage
    if settings is not None:
        settings = clean_settings(settings)
        named = matching_stage(settings)
        if named:
            stage, settings = named, None
    if settings is None and stage not in STAGES:
        raise ValueError(f'There is no stage {stage}.')
    if settings is not None:
        unchanged = settings == assignment.custom_settings
    else:
        unchanged = not assignment.custom_settings and stage == assignment.stage
    if unchanged:
        return False  # don't restart the run count for suggestions
    if settings is not None:
        assignment.custom_settings = settings
    else:
        assignment.stage = stage
        assignment.custom_settings = None
    assignment.save(update_fields=['stage', 'custom_settings', 'updated_at'])
    MemoryStageChange.objects.create(
        assignment=assignment, from_stage=from_stage,
        to_stage=None if settings else assignment.stage, settings=settings,
        changed_by=by, reason=reason)
    return True


def start_run(assignment):
    """Create a practice-log run and the plan the pupil's player carries out."""
    from .models import MemoryRun
    from .progress import SPAN_LEAD_IN_BARS, span_start
    from .runplan import make_plan, run_mode

    piece = assignment.piece
    settings = assignment.run_settings()
    span = span_start(assignment)  # last section first: stage 1 starts part-way
    if span:
        settings = dict(settings, lead_in=SPAN_LEAD_IN_BARS)
    plan = make_plan(piece.structure, settings, names=piece.landmark_names,
                     start_at=(span['key'], span['pass']) if span else None,
                     metronome=assignment.metronome,
                     audio_offset=((piece.import_report or {}).get('click_offset_ms') or 0) / 1000)
    run = MemoryRun.objects.create(
        assignment=assignment,
        stage=None if assignment.custom_settings else assignment.stage,
        settings=settings, mode=run_mode(settings),
        start_landmark=plan['start_label'][:200], plan_seed=plan['seed'],
        piece_revision=piece.revision, share=plan['share'],
        span=assignment.span_sections if span else None)
    plan['run_id'] = str(run.id)
    return run, plan


def practice_summary(assignment, days=14):
    """Counts for the teacher's progress page."""
    from collections import Counter
    from datetime import timedelta
    from django.utils import timezone

    runs = list(assignment.runs.all())
    since = timezone.now() - timedelta(days=days)
    recent = [r for r in runs if r.started_at >= since]
    ratings = Counter(r.rating or 'unrated' for r in runs)
    return {
        'total': len(runs),
        'recent': len(recent),
        'recent_days': len({timezone.localdate(r.started_at) for r in recent}),
        'days': days,
        'last': runs[0].started_at if runs else None,
        'solid': ratings['solid'], 'shaky': ratings['shaky'], 'lost': ratings['lost'],
        'unrated': ratings['unrated'],
    }
