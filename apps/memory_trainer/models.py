import os
import uuid

from django.conf import settings
from django.db import models

from apps.audioplayer.storage import protected_storage
from apps.practice.models import private_storage


def _ext(filename, default='.bin'):
    return os.path.splitext(filename)[1].lower()[:8] or default


def score_upload_path(instance, filename):
    # MIDI and MusicXML are only read on the server: plain private storage
    return f'memory_trainer/{instance.pk}/{uuid.uuid4().hex}{_ext(filename)}'


def part_original_path(instance, filename):
    # Uploaded AIFF/WAV, deleted once converted. Not under audioplayer/, so
    # no signed link can ever reach it.
    return f'memory_trainer/{instance.piece_id}/originals/{uuid.uuid4().hex}{_ext(filename)}'


def part_audio_path(instance, filename):
    # Served to the browser through ProtectedPlayalongStorage's signed links,
    # which only reach files under audioplayer/.
    return f'audioplayer/memory_trainer/{instance.piece_id}/{uuid.uuid4().hex}.m4a'


class MemoryPiece(models.Model):
    """A piece set up for the Memory Trainer. Belongs to one teacher (R29)."""

    class Status(models.TextChoices):
        PROCESSING = 'processing', 'Processing'
        INCOMPLETE = 'incomplete', 'Needs part audio'
        READY = 'ready', 'Ready'
        ERROR = 'error', 'Needs attention'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    teacher = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='memory_pieces')
    title = models.CharField(max_length=200)
    composer = models.ForeignKey('audioplayer.Composer', on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='memory_pieces')
    notes = models.TextField(blank=True, help_text='Private notes (only you see these)')

    midi_file = models.FileField(storage=private_storage, upload_to=score_upload_path, max_length=255)
    musicxml_file = models.FileField(storage=private_storage, upload_to=score_upload_path, max_length=255)
    midi_filename = models.CharField(max_length=255, blank=True)
    musicxml_filename = models.CharField(max_length=255, blank=True)

    # Which MusicXML parts are the pupil's and the click. Blank = guess from the names.
    pupil_score_part = models.CharField(max_length=50, blank=True)
    click_score_part = models.CharField(max_length=50, blank=True)

    last_section_first = models.BooleanField(
        default=False,
        help_text='Pupils learn the final section first and work backwards (stages 1–3).')
    landmark_names = models.JSONField(default=dict, blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PROCESSING)
    structure = models.JSONField(null=True, blank=True)
    import_report = models.JSONField(default=dict, blank=True)
    revision = models.PositiveIntegerField(default=0)
    imported_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['title']
        indexes = [models.Index(fields=['teacher', 'title'])]

    def __str__(self):
        return self.title

    @property
    def is_ready(self):
        return self.status == self.Status.READY and self.structure is not None

    def landmark_name(self, key, default=''):
        return (self.landmark_names or {}).get(key) or default

    def landmarks(self):
        """Landmarks from the import, with the teacher's names applied."""
        out = []
        for lm in (self.structure or {}).get('landmarks', []):
            item = dict(lm)
            item['name'] = self.landmark_name(lm['key'], lm['default_name'])
            out.append(item)
        return out


class MemoryPart(models.Model):
    """One exported part (stem). Exactly one pupil part and at most one click per piece (R2)."""

    class Role(models.TextChoices):
        PUPIL = 'pupil', "Pupil's part"
        ACCOMPANIMENT = 'accompaniment', 'Accompaniment'
        CLICK = 'click', 'Click (metronome)'

    class Status(models.TextChoices):
        PROCESSING = 'processing', 'Processing'
        READY = 'ready', 'Ready'
        FAILED = 'failed', 'Failed'

    piece = models.ForeignKey(MemoryPiece, on_delete=models.CASCADE, related_name='parts')
    name = models.CharField(max_length=100)
    role = models.CharField(max_length=20, choices=Role.choices)
    original_file = models.FileField(storage=private_storage, upload_to=part_original_path,
                                     max_length=255, blank=True)
    audio_file = models.FileField(storage=protected_storage, upload_to=part_audio_path,
                                  max_length=255, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PROCESSING)
    failure_reason = models.CharField(max_length=255, blank=True)
    duration = models.FloatField(null=True, blank=True, help_text='Length of the uploaded file in seconds')
    order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    ROLE_ORDER = {'pupil': 0, 'accompaniment': 1, 'click': 2}

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return f'{self.piece.title}: {self.name}'
