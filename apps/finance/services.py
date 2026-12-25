"""Сервисные функции финансов: периоды и сводки."""
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction as db_transaction
from django.db.models import Q, Sum

from .models import (
    Account,
    Category,
    SavingsAccount,
    SavingsPayout,
    SavingsRate,
    Transaction,
    Transfer,
)

MONEY = Decimal("0.01")
INTEREST_CATEGORY = "Проценты по вкладам"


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
    for transaction in account.transactions.select_related(
        "category", "subcategory"
    ).order_by(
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
                "category": (
                    f"{transaction.category.name} / {transaction.subcategory.name}"
                    if transaction.subcategory
                    else transaction.category.name
                ),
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



# --- Накопительный счёт --------------------------------------------------


def last_day_of_month(year: int, month: int) -> date:
    if month == 12:
        return date(year, 12, 31)
    return date(year, month + 1, 1) - timedelta(days=1)


def _scheduled_date(year: int, month: int, savings: SavingsAccount) -> date:
    if savings.payout_day == SavingsAccount.PayoutDay.MONTH_END:
        return last_day_of_month(year, month)
    day = savings.account.opened_at.day
    last = last_day_of_month(year, month).day
    return date(year, month, min(day, last))


def _base_period_start(savings: SavingsAccount) -> date:
    anchor = savings.payouts.order_by("-period_end").values_list(
        "period_end", flat=True
    ).first()
    if anchor:
        return anchor
    return savings.account.opened_at


def next_payout_date(savings: SavingsAccount, after: date) -> date:
    """Следующая расчётная дата строго позже after."""
    opened = savings.account.opened_at
    base = after if after >= opened else opened
    year, month = base.year, base.month
    candidate = _scheduled_date(year, month, savings)
    if candidate <= after:
        month += 1
        if month > 12:
            month = 1
            year += 1
        candidate = _scheduled_date(year, month, savings)
    return candidate


def savings_next_payout(savings: SavingsAccount) -> date:
    """Дата следующей выплаты по графику."""
    anchor = savings.payouts.order_by("-period_end").values_list(
        "period_end", flat=True
    ).first()
    if anchor:
        after = anchor
    else:
        after = savings.account.opened_at
    return next_payout_date(savings, after)


def balance_on_date(account: Account, value: date) -> Decimal:
    """Баланс счёта на конец указанной даты."""
    totals = account.transactions.filter(date__lte=value).aggregate(
        income=Sum("amount", filter=Q(kind=Transaction.Kind.INCOME)),
        expense=Sum("amount", filter=Q(kind=Transaction.Kind.EXPENSE)),
    )
    incoming = account.incoming_transfers.filter(date__lte=value).aggregate(
        total=Sum("amount")
    )["total"]
    outgoing = account.outgoing_transfers.filter(date__lte=value).aggregate(
        total=Sum("amount")
    )["total"]
    return (
        (account.initial_balance or Decimal("0"))
        + (totals["income"] or Decimal("0"))
        - (totals["expense"] or Decimal("0"))
        + (incoming or Decimal("0"))
        - (outgoing or Decimal("0"))
    ).quantize(MONEY)


def rate_on_date(savings: SavingsAccount, value: date) -> Decimal:
    rate = (
        savings.rates.filter(effective_date__lte=value)
        .order_by("-effective_date")
        .first()
    )
    return rate.rate if rate else Decimal("0")


def current_rate(savings: SavingsAccount) -> Decimal:
    rate = savings.rates.order_by("-effective_date").first()
    return rate.rate if rate else Decimal("0")


def savings_current_period(
    savings: SavingsAccount, today: date | None = None
) -> dict | None:
    """Период, ожидающий выплаты (если расчётная дата уже наступила).

    Первая выплата:
    - «в дату открытия» — через месяц после открытия (14-го → 14-го);
    - «последний день месяца» — в последний день месяца открытия
      (если счёт открыт в последний день месяца — месяц спустя).
    """
    anchor = savings.payouts.order_by("-period_end").values_list(
        "period_end", flat=True
    ).first()
    if anchor:
        period_start = anchor
        period_end = next_payout_date(savings, anchor)
    else:
        period_start = savings.account.opened_at
        opened = period_start
        if savings.payout_day == SavingsAccount.PayoutDay.MONTH_END:
            candidate = last_day_of_month(opened.year, opened.month)
            if candidate <= opened:
                year, month = opened.year, opened.month
                month += 1
                if month > 12:
                    month = 1
                    year += 1
                candidate = last_day_of_month(year, month)
            period_end = candidate
        else:
            year, month = opened.year, opened.month
            month += 1
            if month > 12:
                month = 1
                year += 1
            period_end = _scheduled_date(year, month, savings)
    today = today or date.today()
    if period_end > today:
        return None
    return {"period_start": period_start, "period_end": period_end}


def calculate_savings_income(
    savings: SavingsAccount, period_start: date, period_end: date
) -> Decimal:
    """Расчёт дохода за период [period_start, period_end)."""
    account = savings.account
    if period_end <= period_start:
        return Decimal("0.00")
    days = []
    current = period_start
    while current < period_end:
        days.append((current, balance_on_date(account, current)))
        current += timedelta(days=1)
    if not days:
        return Decimal("0.00")
    if savings.interest_method == SavingsAccount.InterestMethod.DAILY:
        total = Decimal("0.00")
        for day, balance in days:
            if balance <= 0:
                continue
            rate = rate_on_date(savings, day)
            if rate <= 0:
                continue
            total += balance * rate / Decimal("100") / Decimal("365")
        return total.quantize(MONEY, rounding=ROUND_HALF_UP)
    elif savings.interest_method == SavingsAccount.InterestMethod.MIN_MONTHLY:
        min_balance = min(balance for _, balance in days)
        if min_balance <= 0:
            return Decimal("0.00")
        # Ставка на дату выплаты процентов.
        rate = (
            savings.rates.filter(effective_date__lte=period_end)
            .order_by("-effective_date")
            .first()
        )
        rate = rate.rate if rate else Decimal("0")
        if rate <= 0:
            return Decimal("0.00")
        value = (
            min_balance * rate / Decimal("100") * Decimal(len(days)) / Decimal("365")
        )
        return value.quantize(MONEY, rounding=ROUND_HALF_UP)
    else:
        return Decimal("0.00")


@db_transaction.atomic
def pay_savings_interest(
    savings: SavingsAccount,
    amount: Decimal | None = None,
    today: date | None = None,
) -> SavingsPayout:
    """Фиксирует выплату процентов за текущий созревший период."""
    period = savings_current_period(savings, today)
    if period is None:
        raise ValueError("Расчётная дата выплаты ещё не наступила.")
    period_start = period["period_start"]
    period_end = period["period_end"]
    if SavingsPayout.objects.filter(
        savings_account=savings, period_end=period_end
    ).exists():
        raise ValueError("Проценты за этот период уже выплачены.")
    calculated = calculate_savings_income(savings, period_start, period_end)
    amount = calculated if amount is None else Decimal(amount)
    amount = amount.quantize(MONEY, rounding=ROUND_HALF_UP)
    if amount < 0:
        raise ValueError("Сумма дохода не может быть отрицательной.")

    transaction = None
    if amount > 0:
        category, _ = Category.objects.get_or_create(
            user_id=savings.account.user_id,
            name=INTEREST_CATEGORY,
            kind=Category.Kind.INCOME,
        )
        transaction = Transaction.objects.create(
            user_id=savings.account.user_id,
            account=savings.account,
            category=category,
            kind=Category.Kind.INCOME,
            amount=amount,
            date=period_end,
            comment=(
                f"Проценты по накопительному счёту "
                f"«{savings.account.display_name}»"
            ),
        )
    payout = SavingsPayout.objects.create(
        savings_account=savings,
        period_start=period_start,
        period_end=period_end,
        calculated_amount=calculated,
        amount=amount,
        transaction=transaction,
    )
    return payout


def set_savings_rate(
    savings: SavingsAccount, rate: Decimal, effective_date: date
) -> SavingsRate:
    if effective_date < savings.account.opened_at:
        raise ValueError("Дата начала действия ставки не может быть раньше открытия счёта.")
    if rate is None or rate < 0:
        raise ValueError("Ставка не может быть отрицательной.")
    existing = savings.rates.filter(effective_date=effective_date).first()
    if existing:
        existing.rate = rate
        existing.save(update_fields=["rate"])
        return existing
    return SavingsRate.objects.create(
        savings_account=savings, rate=rate, effective_date=effective_date
    )
