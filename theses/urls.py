from django.urls import path

from . import views

app_name = "theses"

urlpatterns = [
    path("", views.mine, name="mine"),
    path("review/", views.review, name="review"),
    path("<int:pk>/", views.project, name="project"),
    path("<int:pk>/submit/", views.submit, name="submit"),
    path("work/<int:pk>/decide/", views.decide, name="decide"),
    path("work/<int:pk>/file/", views.download, name="download"),
]
