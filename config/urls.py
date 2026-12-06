from django.contrib import admin
from django.urls import include, path

from accounts.views import home

urlpatterns = [
    path("", home, name="home"),
    # Sign in, sign out and password reset pages: /accounts/login/, /accounts/logout/ ...
    path("accounts/", include("django.contrib.auth.urls")),
    # Staff screens.
    path("admin/", admin.site.urls),
]
