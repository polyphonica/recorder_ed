from django.contrib import admin

from .models import MemoryAssignment, MemoryPart, MemoryPiece, MemoryRun, MemoryStageChange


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


class MemoryStageChangeInline(admin.TabularInline):
    model = MemoryStageChange
    extra = 0
    readonly_fields = ('from_stage', 'to_stage', 'settings', 'changed_by', 'reason', 'at')
    can_delete = False


@admin.register(MemoryAssignment)
class MemoryAssignmentAdmin(admin.ModelAdmin):
    list_display = ('piece', 'student', 'child_profile', 'teacher', 'stage', 'is_active', 'created_at')
    list_filter = ('is_active', 'stage')
    search_fields = ('piece__title', 'student__username', 'student__email', 'teacher__username')
    raw_id_fields = ('student', 'teacher', 'child_profile', 'piece')
    inlines = [MemoryStageChangeInline]


@admin.register(MemoryRun)
class MemoryRunAdmin(admin.ModelAdmin):
    list_display = ('assignment', 'started_at', 'stage', 'mode', 'start_landmark', 'rating')
    list_filter = ('rating', 'mode')
    raw_id_fields = ('assignment',)
    readonly_fields = ('started_at',)
