"""Сервисы бюджетов: расход по категории и статус исполнения."""
from datetime import date
from decimal import Decimal

from django.db.models import Sum

from apps.finance.models import Category, Transaction
from apps.finance.services import month_bounds

from .models import Budget


def spent_for_category(user, category, period: date) -> Decimal:
    start, end = month_bounds(period)
    total = Transaction.objects.filter(
        user=user,
        category=category,
        kind=Category.Kind.EXPENSE,
        date__gte=start,
        date__lte=end,
    ).aggregate(total=Sum("amount"))["total"]
    return total or Decimal("0.00")


def budget_rows(user, period: date) -> list[dict]:
    rows = []
    for budget in (
        Budget.objects.filter(user=user, period=period)
        .select_related("category")
        .order_by("category__name")
    ):
        spent = spent_for_category(user, budget.category, period)
        remaining = budget.limit_amount - spent
        percent = int(spent / budget.limit_amount * 100) if budget.limit_amount else 0
        rows.append(
            {
                "budget": budget,
                "spent": spent,
                "remaining": remaining,
                "percent": percent,
                "is_over": spent > budget.limit_amount,
            }
        )
    return rows
