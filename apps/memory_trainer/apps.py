from django.apps import AppConfig


class MemoryTrainerConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.memory_trainer'
    label = 'memory_trainer'
    verbose_name = 'Memory Trainer'

    def ready(self):
        from . import signals  # noqa: F401
