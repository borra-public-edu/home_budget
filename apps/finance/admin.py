from django.contrib import admin

from .models import (
    Account,
    Bank,
    Category,
    SavingsAccount,
    SavingsPayout,
    SavingsRate,
    Subcategory,
    Transaction,
    Transfer,
)


@admin.register(Bank)
class BankAdmin(admin.ModelAdmin):
    list_display = ("name", "user")
    search_fields = ("name",)


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "number",
        "user",
        "type",
        "bank",
        "comment",
        "initial_balance",
        "is_active",
    )
    list_filter = ("type", "is_active", "bank")
    search_fields = ("name", "number", "bank__name")


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "kind", "is_archived")
    list_filter = ("kind", "is_archived")
    search_fields = ("name",)


@admin.register(Subcategory)
class SubcategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "user")
    list_filter = ("category__kind",)
    search_fields = ("name", "category__name")


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = (
        "date",
        "user",
        "kind",
        "amount",
        "account",
        "category",
        "subcategory",
    )
    list_filter = ("kind", "date")
    search_fields = ("comment",)


@admin.register(Transfer)
class TransferAdmin(admin.ModelAdmin):
    list_display = ("date", "user", "from_account", "to_account", "amount")
    list_filter = ("date",)


@admin.register(SavingsAccount)
class SavingsAccountAdmin(admin.ModelAdmin):
    list_display = ("account", "payout_day", "interest_method")
    list_filter = ("payout_day", "interest_method")


@admin.register(SavingsRate)
class SavingsRateAdmin(admin.ModelAdmin):
    list_display = ("savings_account", "rate", "effective_date")
    list_filter = ("effective_date",)


@admin.register(SavingsPayout)
class SavingsPayoutAdmin(admin.ModelAdmin):
    list_display = (
        "savings_account",
        "period_start",
        "period_end",
        "calculated_amount",
        "amount",
    )
