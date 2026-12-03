from django.db.models.signals import post_delete
from django.dispatch import receiver

from .models import MemoryPart, MemoryPiece
from .services import delete_files_on_commit


@receiver(post_delete, sender=MemoryPiece)
def delete_piece_files(sender, instance, **kwargs):
    delete_files_on_commit([instance.midi_file, instance.musicxml_file])


@receiver(post_delete, sender=MemoryPart)
def delete_part_files(sender, instance, **kwargs):
    delete_files_on_commit([instance.original_file, instance.audio_file])
