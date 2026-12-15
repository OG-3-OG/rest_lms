from django.contrib import admin
from django.urls import include, path

from accounts.views import home

urlpatterns = [
    path("", home, name="home"),
    # Sign in, sign out and password reset pages: /accounts/login/, /accounts/logout/ ...
    path("accounts/", include("django.contrib.auth.urls")),
    path("register/", include("registration.urls")),
    path("account/", include("billing.urls")),
    path("courses/", include("teaching.urls")),
    path("records/", include("records.urls")),
    # Staff screens.
    path("admin/", admin.site.urls),
]
