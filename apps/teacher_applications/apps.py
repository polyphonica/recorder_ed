from django.apps import AppConfig


class TeacherApplicationsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.teacher_applications'
    verbose_name = 'Teacher Applications'

    def ready(self):
        from . import signals  # noqa: F401
