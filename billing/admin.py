from django import forms
from django.contrib import admin, messages
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import format_html

from . import services
from .models import AccountEntry, BillingSettings, FeeType, OnlinePayment, PaymentPlan, Payout, RefundTier, TuitionBand


@admin.register(BillingSettings)
class BillingSettingsAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not BillingSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        return redirect("admin:billing_billingsettings_change", BillingSettings.load().pk)


@admin.register(TuitionBand)
class TuitionBandAdmin(admin.ModelAdmin):
    list_display = ("name", "min_credits_earned", "rate_per_credit")


@admin.register(FeeType)
class FeeTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "amount", "refundable", "is_active")


@admin.register(RefundTier)
class RefundTierAdmin(admin.ModelAdmin):
    list_display = ("up_to_day", "refund_percent")


@admin.register(AccountEntry)
class AccountEntryAdmin(admin.ModelAdmin):
    """
    The ledger. Add fees, office payments (cash/check) and adjustments here.
    Posted entries can't be changed or deleted: fix a mistake with an Adjustment.
    """

    list_display = ("posted_on", "student", "kind", "description", "amount", "term", "method", "reference")
    list_filter = ("kind", "term", "method", "posted_on")
    search_fields = ("student__student_number", "student__user__last_name", "description", "reference")
    autocomplete_fields = ("student",)
    date_hierarchy = "posted_on"
    fields = ("student", "kind", "fee_type", "term", "description", "amount", "posted_on", "method", "reference")

    def get_readonly_fields(self, request, obj=None):
        if obj is None:
            return ()
        return self.fields + ("registration", "program_enrollment", "created_by", "created_at", "statement_link")

    def get_fields(self, request, obj=None):
        return self.get_readonly_fields(request, obj) if obj else self.fields

    def formfield_for_choice_field(self, db_field, request, **kwargs):
        if db_field.name == "kind":
            # Tuition and refunds come from registration; payouts from the Payouts screen.
            allowed = {AccountEntry.Kind.FEE, AccountEntry.Kind.PAYMENT, AccountEntry.Kind.ADJUSTMENT}
            kwargs["choices"] = [c for c in db_field.choices if c[0] in allowed]
        return super().formfield_for_choice_field(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
            if obj.kind == AccountEntry.Kind.FEE and obj.fee_type and not obj.amount:
                obj.amount = obj.fee_type.amount
        super().save_model(request, obj, form, change)

    def has_change_permission(self, request, obj=None):
        return obj is None and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Statement")
    def statement_link(self, obj):
        url = reverse("billing:student_account", args=[obj.student.student_number])
        return format_html('<a href="{}">Open {}\'s statement</a>', url, obj.student.student_number)


@admin.register(PaymentPlan)
class PaymentPlanAdmin(admin.ModelAdmin):
    list_display = ("student", "term", "installments", "first_due_on", "interval_days")
    list_filter = ("term",)
    search_fields = ("student__student_number", "student__user__last_name")
    autocomplete_fields = ("student",)


@admin.register(OnlinePayment)
class OnlinePaymentAdmin(admin.ModelAdmin):
    list_display = ("created_at", "student", "amount", "status", "refunded_amount", "stripe_payment_intent")
    list_filter = ("status",)
    search_fields = ("student__student_number", "student__user__last_name", "stripe_payment_intent", "stripe_session_id")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class PayoutForm(forms.ModelForm):
    class Meta:
        model = Payout
        fields = ("student", "amount", "method", "online_payment", "reference", "note")

    def clean(self):
        data = super().clean()
        if not self.errors:
            try:
                services.validate_payout(Payout(**{k: data.get(k) for k in ("student", "amount", "method", "online_payment")}))
            except services.PayoutError as error:
                raise forms.ValidationError(str(error))
        return data


@admin.register(Payout)
class PayoutAdmin(admin.ModelAdmin):
    """Send money back to a student with a credit balance: by Stripe card refund, check or cash."""

    list_display = ("created_at", "student", "amount", "method", "reference", "created_by")
    list_filter = ("method",)
    search_fields = ("student__student_number", "student__user__last_name", "reference")
    autocomplete_fields = ("student",)
    fields = ("student", "amount", "method", "online_payment", "reference", "note")

    def has_change_permission(self, request, obj=None):
        return obj is None and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False

    form = PayoutForm

    def save_model(self, request, obj, form, change):
        services.issue_payout(obj, request.user)

    def add_view(self, request, form_url="", extra_context=None):
        try:
            return super().add_view(request, form_url, extra_context)
        except Exception as error:  # e.g. Stripe refused the refund; nothing was saved
            self.message_user(request, f"The payout was not made: {error}", messages.ERROR)
            return redirect(request.path)
