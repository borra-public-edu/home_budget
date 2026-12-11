from django.contrib import admin

from .models import Account, Bank, Category, Transaction, Transfer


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


@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ("date", "user", "kind", "amount", "account", "category")
    list_filter = ("kind", "date")
    search_fields = ("comment",)


@admin.register(Transfer)
class TransferAdmin(admin.ModelAdmin):
    list_display = ("date", "user", "from_account", "to_account", "amount")
    list_filter = ("date",)
