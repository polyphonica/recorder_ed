def memory_trainer_nav(request):
    """Whether to show "Memory Trainer" in the student menu.

    A callable, so the query only runs on pages that draw the menu.
    """
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return {}

    def has_memory_pieces():
        from .models import MemoryAssignment
        return MemoryAssignment.objects.filter(student=user, is_active=True).exists()

    return {'has_memory_pieces': has_memory_pieces}
