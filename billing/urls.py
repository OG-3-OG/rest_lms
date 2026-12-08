from django.urls import path

from . import views

app_name = "billing"

urlpatterns = [
    path("", views.my_account, name="account"),
    path("student/<str:student_number>/", views.student_account, name="student_account"),
    path("plan/<int:term_id>/", views.start_payment_plan, name="plan"),
    path("pay/", views.pay, name="pay"),
    path("pay/done/", views.pay_done, name="pay_done"),
    path("stripe/webhook/", views.stripe_webhook, name="stripe_webhook"),
]
