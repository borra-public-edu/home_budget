from django.contrib import admin

from .models import Budget


@admin.register(Budget)
class BudgetAdmin(admin.ModelAdmin):
    list_display = ("period", "user", "category", "limit_amount")
    list_filter = ("period",)
