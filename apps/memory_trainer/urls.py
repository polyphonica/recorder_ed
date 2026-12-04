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
]
