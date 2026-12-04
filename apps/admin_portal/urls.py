"""
Admin Portal URL Configuration
"""
from django.urls import path, include
from . import help_views, views, teacher_views
from apps.teacher_applications import views as app_views

app_name = 'admin_portal'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('support/', include('apps.admin_portal.urls_support')),
    path('finance/', include('apps.admin_portal.urls_finance')),

    # Help centre: review, publish and unpublish articles (text lives in docs/help)
    path('help/', help_views.help_dashboard, name='help_dashboard'),
    path('help/articles/<uuid:article_id>/status/', help_views.help_article_status, name='help_article_status'),

    # Teacher directory
    path('teachers/', teacher_views.teacher_list, name='teachers_list'),
    path('teachers/<int:user_id>/', teacher_views.teacher_detail, name='teachers_detail'),
    path('teachers/<int:user_id>/approve-profile/', teacher_views.teacher_approve_profile, name='teachers_approve_profile'),
    path('teachers/<int:user_id>/hidden/', teacher_views.teacher_set_hidden, name='teachers_set_hidden'),
    path('teachers/<int:user_id>/featured/', teacher_views.teacher_set_featured, name='teachers_set_featured'),
    path('teachers/<int:user_id>/suspend/', teacher_views.teacher_suspend, name='teachers_suspend'),
    path('teachers/<int:user_id>/reactivate/', teacher_views.teacher_reactivate, name='teachers_reactivate'),
    path('refunds/', teacher_views.refund_list, name='refunds_list'),
    path('refunds/<int:refund_id>/resolve/', teacher_views.refund_resolve, name='refunds_resolve'),

    # Teacher applications admin - inline to avoid namespace issues
    path('applications/', app_views.application_list, name='applications_list'),
    path('applications/<int:application_id>/', app_views.application_detail, name='applications_detail'),
    path('applications/<int:application_id>/approve/', app_views.approve_application, name='applications_approve'),
    path('applications/<int:application_id>/reject/', app_views.reject_application, name='applications_reject'),
    path('applications/<int:application_id>/on-hold/', app_views.set_application_on_hold, name='applications_on_hold'),
    path('applications/<int:application_id>/notes/', app_views.update_application_notes, name='applications_update_notes'),
]
