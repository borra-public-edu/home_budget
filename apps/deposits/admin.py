from django.contrib import admin

from .models import Deposit, DepositTerm


class DepositTermInline(admin.TabularInline):
    model = DepositTerm
    extra = 0


@admin.register(Deposit)
class DepositAdmin(admin.ModelAdmin):
    list_display = (
        "bank",
        "user",
        "account",
        "term_days",
        "term_months_display",
        "status",
        "closed_at",
    )
    list_filter = ("status", "account__bank")
    list_select_related = ("account__bank", "user")
    inlines = [DepositTermInline]

    @admin.display(description="Срок, мес.")
    def term_months_display(self, obj):
        return obj.term_months


@admin.register(DepositTerm)
class DepositTermAdmin(admin.ModelAdmin):
    list_display = (
        "deposit",
        "start_date",
        "end_date",
        "interest_rate",
        "accrued_interest",
        "closed_early",
    )
    list_filter = ("closed_early",)
