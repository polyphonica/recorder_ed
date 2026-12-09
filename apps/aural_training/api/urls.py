from django.urls import path
from .views import (
    LoadProgressAPIView, StartSessionAPIView,
    RecordAnswerAPIView, UnlockIntervalsAPIView, EndSessionAPIView,
    VoiceSettingsAPIView, ScaleProgressAPIView, SkillAttemptAPIView, ResetProgressAPIView,
    CadenceProgressAPIView, IntervalSettingsAPIView, SkillPractisedAPIView,
)

app_name = 'aural_training_api'

urlpatterns = [
    path('progress/', LoadProgressAPIView.as_view(), name='load-progress'),
    path('session/start/', StartSessionAPIView.as_view(), name='start-session'),
    path('session/answer/', RecordAnswerAPIView.as_view(), name='record-answer'),
    path('session/unlock/', UnlockIntervalsAPIView.as_view(), name='unlock-intervals'),
    path('session/end/', EndSessionAPIView.as_view(), name='end-session'),
    path('voice/', VoiceSettingsAPIView.as_view(), name='voice-settings'),
    path('intervals/settings/', IntervalSettingsAPIView.as_view(), name='interval-settings'),
    path('scale/progress/', ScaleProgressAPIView.as_view(), name='scale-progress'),
    path('cadence/progress/', CadenceProgressAPIView.as_view(), name='cadence-progress'),
    path('skill/attempt/', SkillAttemptAPIView.as_view(), name='skill-attempt'),
    path('skill/practised/', SkillPractisedAPIView.as_view(), name='skill-practised'),
    path('progress/reset/', ResetProgressAPIView.as_view(), name='reset-progress'),
]
