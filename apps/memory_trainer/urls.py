from django.urls import path

from . import views

app_name = 'memory_trainer'

urlpatterns = [
    # Teacher: pieces
    path('pieces/', views.PieceListView.as_view(), name='piece_list'),
    path('pieces/new/', views.PieceCreateView.as_view(), name='piece_create'),
    path('pieces/<uuid:pk>/', views.PieceDetailView.as_view(), name='piece_detail'),
    path('pieces/<uuid:pk>/edit/', views.PieceEditView.as_view(), name='piece_edit'),
    path('pieces/<uuid:pk>/delete/', views.PieceDeleteView.as_view(), name='piece_delete'),
    path('pieces/<uuid:pk>/check-again/', views.PieceReimportView.as_view(), name='piece_reimport'),
    path('pieces/<uuid:pk>/landmarks/', views.LandmarkNamesView.as_view(), name='landmark_names'),
    path('pieces/<uuid:pk>/preview-plan/', views.PreviewPlanView.as_view(), name='preview_plan'),

    # Teacher: parts
    path('pieces/<uuid:pk>/parts/new/', views.PartCreateView.as_view(), name='part_create'),
    path('pieces/<uuid:pk>/parts/<int:part_pk>/edit/', views.PartEditView.as_view(), name='part_edit'),
    path('pieces/<uuid:pk>/parts/<int:part_pk>/delete/', views.PartDeleteView.as_view(), name='part_delete'),
    path('parts/<int:part_pk>/audio/', views.PartAudioView.as_view(), name='part_audio'),

    # Teacher: assigning and progress
    path('pieces/<uuid:pk>/assign/', views.AssignView.as_view(), name='assign'),
    path('assignments/<uuid:pk>/', views.AssignmentDetailView.as_view(), name='assignment_detail'),
    path('assignments/<uuid:pk>/active/', views.AssignmentActiveView.as_view(), name='assignment_active'),

    # Pupil
    path('my/', views.MyPiecesView.as_view(), name='my_pieces'),
    path('my/<uuid:pk>/', views.PupilPlayerView.as_view(), name='pupil_player'),
    path('my/<uuid:pk>/metronome/', views.PupilMetronomeView.as_view(), name='pupil_metronome'),
    path('my/<uuid:pk>/runs/start/', views.RunStartView.as_view(), name='run_start'),
    path('my/<uuid:pk>/suggestion/', views.SuggestionAnswerView.as_view(), name='suggestion_answer'),
    path('assignments/<uuid:pk>/span-reset/', views.SpanResetView.as_view(), name='span_reset'),
    path('runs/<uuid:run_pk>/rate/', views.RunRateView.as_view(), name='run_rate'),
]
