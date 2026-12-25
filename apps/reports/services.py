"""Сервисы отчётов: сводки, разбивка по категориям, динамика по месяцам."""
from datetime import date
from decimal import Decimal

from django.db.models import Sum
from django.db.models.functions import TruncMonth

from apps.finance.models import Category, Transaction


def report_data(user, start: date, end: date) -> dict:
    qs = Transaction.objects.filter(user=user, date__gte=start, date__lte=end)

    income = qs.filter(kind=Category.Kind.INCOME).aggregate(t=Sum("amount"))["t"] or Decimal("0.00")
    expense = qs.filter(kind=Category.Kind.EXPENSE).aggregate(t=Sum("amount"))["t"] or Decimal("0.00")

    by_category = list(
        qs.values("kind", "category__name")
        .annotate(total=Sum("amount"))
        .order_by("kind", "-total")
    )

    monthly_raw = (
        qs.annotate(month=TruncMonth("date"))
        .values("month", "kind")
        .annotate(total=Sum("amount"))
        .order_by("month")
    )
    monthly: dict[date, dict] = {}
    for row in monthly_raw:
        month = row["month"]
        if hasattr(month, "date"):
            month = month.date()
        bucket = monthly.setdefault(
            month, {"income": Decimal("0.00"), "expense": Decimal("0.00")}
        )
        bucket[row["kind"]] = row["total"]

    monthly_rows = [
        {
            "month": month,
            "income": values["income"],
            "expense": values["expense"],
            "balance": values["income"] - values["expense"],
        }
        for month, values in sorted(monthly.items())
    ]

    by_subcategory = list(
        qs.filter(subcategory__isnull=False)
        .values("kind", "category__name", "subcategory__name")
        .annotate(total=Sum("amount"))
        .order_by("kind", "category__name", "-total")
    )
    expense_categories = [
        row for row in by_category if row["kind"] == Category.Kind.EXPENSE
    ]
    income_categories = [
        row for row in by_category if row["kind"] == Category.Kind.INCOME
    ]
    expense_subcategories = [
        row for row in by_subcategory if row["kind"] == Category.Kind.EXPENSE
    ]
    income_subcategories = [
        row for row in by_subcategory if row["kind"] == Category.Kind.INCOME
    ]

    return {
        "start": start,
        "end": end,
        "income": income,
        "expense": expense,
        "balance": income - expense,
        "by_category": by_category,
        "expense_categories": expense_categories,
        "income_categories": income_categories,
        "expense_subcategories": expense_subcategories,
        "income_subcategories": income_subcategories,
        "monthly": monthly_rows,
        "chart": {
            "labels": [row["month"].strftime("%m.%Y") for row in monthly_rows],
            "income": [float(row["income"]) for row in monthly_rows],
            "expense": [float(row["expense"]) for row in monthly_rows],
        },
        "category_chart": {
            "labels": [row["category__name"] for row in by_category if row["kind"] == "expense"],
            "values": [float(row["total"]) for row in by_category if row["kind"] == "expense"],
        },
    }
