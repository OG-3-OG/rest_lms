from django.urls import path

from . import views

app_name = "records"

urlpatterns = [
    path("", views.my_record, name="mine"),
    path("transcripts/request/", views.request_transcript, name="request"),
    path("transcripts/<int:pk>/cancel/", views.cancel_request, name="cancel"),
    path("transcripts/<int:pk>/pdf/", views.issued_pdf, name="issued_pdf"),
    path("transcripts/", views.request_queue, name="requests"),
    path("transcripts/<int:pk>/issue/", views.issue, name="issue"),
    path("students/", views.student_search, name="students"),
    path("students/<int:pk>/", views.student_record, name="student"),
    path("students/<int:pk>/preview.pdf", views.preview_pdf, name="preview_pdf"),
    path("standing/", views.standing, name="standing"),
    path("standing/<int:pk>/decision/", views.dean_decision, name="decision"),
    path("graduation/", views.graduation, name="graduation"),
    path("graduation/<int:pk>/confer/", views.confer, name="confer"),
]
