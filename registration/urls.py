from django.urls import path

from . import views

app_name = "registration"

urlpatterns = [
    path("", views.register_home, name="home"),
    path("<int:pk>/drop/", views.request_drop, name="drop"),
    path("<int:pk>/audit/", views.switch_audit, name="audit"),
    path("advising/", views.advising, name="advising"),
    path("drops/", views.drop_requests, name="drops"),
]
