import logging
import os
import tempfile

from celery import shared_task
from django.core.files import File
from django.db import transaction
from django.utils import timezone

from .audio import AudioError, convert_to_m4a, onsets, probe
from .models import MemoryPart, MemoryPiece
from .score_import.build import build

logger = logging.getLogger(__name__)

MAX_PART_SECONDS = 20 * 60
LENGTH_TOLERANCE_S = 0.001   # Sibelius exports every part to the same length


@shared_task
def process_part(part_pk):
    """Convert an uploaded part to mono AAC, then re-import the piece once
    no other part is still processing."""
    part = MemoryPart.objects.filter(pk=part_pk).select_related('piece').first()
    if part is None or part.status != MemoryPart.Status.PROCESSING or not part.original_file:
        return

    old_audio = part.audio_file.name
    try:
        with tempfile.TemporaryDirectory() as tmp:
            src = part.original_file.path
            duration = probe(src)
            if duration > MAX_PART_SECONDS:
                raise AudioError("This part is longer than 20 minutes.")
            dst = os.path.join(tmp, 'part.m4a')
            convert_to_m4a(src, dst)
            with open(dst, 'rb') as fh:
                part.audio_file.save('part.m4a', File(fh), save=False)
        part.duration = duration
        part.status = MemoryPart.Status.READY
        part.failure_reason = ''
    except AudioError as exc:
        part.status = MemoryPart.Status.FAILED
        part.failure_reason = str(exc)
    except Exception:
        logger.exception("Processing Memory Trainer part %s failed", part_pk)
        part.status = MemoryPart.Status.FAILED
        part.failure_reason = "The audio couldn't be processed."

    original = part.original_file
    storage, original_name = original.storage, original.name
    part.original_file = ''

    with transaction.atomic():
        # Lock the piece so two parts finishing together can't both miss the import
        piece = MemoryPiece.objects.select_for_update().get(pk=part.piece_id)
        part.save()
        still_processing = piece.parts.filter(status=MemoryPart.Status.PROCESSING).exists()
        if not still_processing:
            transaction.on_commit(lambda: import_piece.delay(str(piece.pk)))

    stale = [(storage, original_name)]
    if old_audio and old_audio != part.audio_file.name:
        stale.append((part.audio_file.storage, old_audio))
    for store, name in stale:
        try:
            store.delete(name)
        except OSError:
            logger.warning("Could not delete Memory Trainer file %s", name)


@shared_task
def import_piece(piece_pk):
    """Read the piece's MIDI + MusicXML, check them against the part audio,
    and save the structure the player uses."""
    piece = MemoryPiece.objects.filter(pk=piece_pk).first()
    if piece is None:
        return
    parts = list(piece.parts.all())
    if any(p.status == MemoryPart.Status.PROCESSING for p in parts):
        return  # the last part to finish starts the import

    try:
        structure, report = _import(piece, parts)
    except Exception:
        logger.exception("Memory Trainer import of piece %s failed", piece_pk)
        structure, report = None, {'errors': ["Something went wrong reading this piece. Please try again."],
                                   'warnings': []}

    missing = report.get('missing_parts', [])
    with transaction.atomic():
        locked = MemoryPiece.objects.select_for_update().get(pk=piece.pk)
        previous = locked.status
        locked.import_report = report
        locked.imported_at = timezone.now()
        if report['errors']:
            # Keep the last good structure so pupils can carry on meanwhile
            locked.status = MemoryPiece.Status.ERROR
        elif missing:
            locked.structure = structure
            locked.status = MemoryPiece.Status.INCOMPLETE
        else:
            locked.structure = structure
            locked.status = MemoryPiece.Status.READY
            locked.revision += 1
        locked.save(update_fields=['import_report', 'imported_at', 'status', 'structure', 'revision',
                                   'updated_at'])

    if locked.status == MemoryPiece.Status.ERROR and previous != MemoryPiece.Status.ERROR:
        from .notifications import send_import_failed
        send_import_failed(locked)


def _import(piece, parts):
    click_onsets = None
    report_extra_errors, missing = [], []

    by_role = {}
    for p in parts:
        by_role.setdefault(p.role, []).append(p)
    failed = [p for p in parts if p.status == MemoryPart.Status.FAILED]
    for p in failed:
        report_extra_errors.append(f"{p.name}: {p.failure_reason or 'the audio could not be processed.'}")
    if len(by_role.get('pupil', [])) > 1:
        report_extra_errors.append("Only one part can be the pupil's part.")
    if len(by_role.get('click', [])) > 1:
        report_extra_errors.append("Only one part can be the click.")
    if not by_role.get('pupil'):
        missing.append("the pupil's part")

    ready = [p for p in parts if p.status == MemoryPart.Status.READY and p.duration is not None]
    if ready:
        longest = max(p.duration for p in ready)
        shortest = min(p.duration for p in ready)
        if longest - shortest > LENGTH_TOLERANCE_S:
            lengths = ', '.join(f"{p.name} {p.duration:.3f} s" for p in ready)
            report_extra_errors.append(
                f"The part audio files aren't all the same length ({lengths}). "
                "Please export every part from Sibelius in one go.")

    clicks = [p for p in by_role.get('click', []) if p.status == MemoryPart.Status.READY]
    if clicks:
        try:
            click_onsets = onsets(clicks[0].audio_file.path)
        except AudioError as exc:
            report_extra_errors.append(str(exc))

    with piece.midi_file.open('rb') as fh:
        midi_bytes = fh.read()
    with piece.musicxml_file.open('rb') as fh:
        xml_bytes = fh.read()

    structure, report = build(
        midi_bytes, xml_bytes, piece.musicxml_filename or piece.musicxml_file.name,
        pupil_part_id=piece.pupil_score_part, click_part_id=piece.click_score_part,
        click_audio_onsets=click_onsets,
    )
    report['errors'] = report_extra_errors + report['errors']
    if structure is None and not report['errors']:
        report['errors'].append("The piece couldn't be read.")
    if ready:
        report['audio_duration'] = round(max(p.duration for p in ready), 3)
        if structure and report['audio_duration'] < structure['duration'] - 0.05:
            report['errors'].append(
                f"The part audio ({report['audio_duration']:.1f} s) is shorter than the piece in the MIDI "
                f"({structure['duration']:.1f} s). Please export the audio and MIDI from the same score.")
    report['missing_parts'] = missing
    if not by_role.get('accompaniment'):
        report['warnings'].append("There's no accompaniment part yet. Pupils fill the gaps over the "
                                  "accompaniment, so most pieces need one.")
    return structure, report
