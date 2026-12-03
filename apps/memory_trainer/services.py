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
