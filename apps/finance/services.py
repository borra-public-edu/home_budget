"""Сервисные функции финансов: периоды и сводки."""
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Sum

from .models import Account, Transaction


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


def account_balance_history(account: Account) -> list[dict]:
    """История изменения баланса счёта.

    Записи возвращаются от новых к старым: последнее изменение баланса идёт
    первым, запись об открытии счёта с начальным балансом — последней.
    В каждой строке указан баланс после изменения.
    """
    initial = account.initial_balance or Decimal("0.00")
    opening = {
        "date": account.opened_at,
        "kind": "opening",
        "kind_display": "Создание счёта",
        "category": "Начальный баланс",
        "amount": initial,
        "balance": initial,
        "comment": "",
        "is_positive": initial > 0,
        "is_negative": initial < 0,
    }

    events = []
    for transaction in account.transactions.select_related("category").order_by(
        "date", "id"
    ):
        amount = (
            transaction.amount
            if transaction.kind == Transaction.Kind.INCOME
            else -transaction.amount
        )
        events.append(
            {
                "date": transaction.date,
                "kind": transaction.kind,
                "kind_display": transaction.get_kind_display(),
                "category": transaction.category.name,
                "amount": amount,
                "comment": transaction.comment,
                "is_positive": amount > 0,
                "is_negative": amount < 0,
                "_sort": (
                    transaction.date,
                    transaction.created_at,
                    1,
                    transaction.pk,
                ),
            }
        )

    for transfer in account.incoming_transfers.select_related("from_account").order_by(
        "date", "id"
    ):
        events.append(
            {
                "date": transfer.date,
                "kind": "transfer_in",
                "kind_display": "Перевод (поступление)",
                "category": (
                    f"Перевод со счёта «{transfer.from_account.display_name}»"
                ),
                "amount": transfer.amount,
                "comment": transfer.comment,
                "is_positive": True,
                "is_negative": False,
                "_sort": (transfer.date, transfer.created_at, 2, transfer.pk),
            }
        )

    for transfer in account.outgoing_transfers.select_related("to_account").order_by(
        "date", "id"
    ):
        events.append(
            {
                "date": transfer.date,
                "kind": "transfer_out",
                "kind_display": "Перевод (списание)",
                "category": f"Перевод на счёт «{transfer.to_account.display_name}»",
                "amount": -transfer.amount,
                "comment": transfer.comment,
                "is_positive": False,
                "is_negative": True,
                "_sort": (transfer.date, transfer.created_at, 2, transfer.pk),
            }
        )

    events.sort(key=lambda event: event["_sort"])

    balance = initial
    for event in events:
        balance += event["amount"]
        event["balance"] = balance
        event.pop("_sort")

    return list(reversed([opening, *events]))

