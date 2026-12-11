"""Сервисные функции финансов: периоды и сводки."""
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum

from .models import Transaction


def month_bounds(value: date) -> tuple[date, date]:
    """Первое и последнее число месяца, содержащего дату."""
    start = value.replace(day=1)
    if start.month == 12:
        end = date(start.year, 12, 31)
    else:
        end = date(start.year, start.month + 1, 1) - timedelta(days=1)
    return start, end


def period_totals(user, start: date, end: date) -> dict[str, Decimal]:
    """Доходы и расходы за период [start, end]."""
    qs = Transaction.objects.filter(user=user, date__gte=start, date__lte=end)
    income = qs.filter(kind=Transaction.Kind.INCOME).aggregate(t=Sum("amount"))["t"]
    expense = qs.filter(kind=Transaction.Kind.EXPENSE).aggregate(t=Sum("amount"))["t"]
    income = income or Decimal("0.00")
    expense = expense or Decimal("0.00")
    return {"income": income, "expense": expense, "balance": income - expense}


def total_balance(user) -> Decimal:
    return sum((account.balance for account in user.accounts.all()), Decimal("0.00"))
