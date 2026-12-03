from django.contrib import admin

from .models import MemoryPart, MemoryPiece


class MemoryPartInline(admin.TabularInline):
    model = MemoryPart
    extra = 0
    fields = ('name', 'role', 'status', 'duration', 'failure_reason', 'order')
    readonly_fields = ('status', 'duration', 'failure_reason')


@admin.register(MemoryPiece)
class MemoryPieceAdmin(admin.ModelAdmin):
    list_display = ('title', 'teacher', 'status', 'revision', 'updated_at')
    list_filter = ('status',)
    search_fields = ('title', 'teacher__username', 'teacher__email')
    readonly_fields = ('status', 'revision', 'imported_at', 'import_report', 'structure')
    inlines = [MemoryPartInline]
