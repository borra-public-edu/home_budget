"""Главная страница (дашборд)."""
from datetime import date

from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from apps.budgets.services import budget_rows
from apps.deposits.models import Deposit
from apps.finance.models import Account
from apps.finance.services import month_bounds, period_totals, savings_next_payout


@login_required
def dashboard(request):
    today = date.today()
    start, end = month_bounds(today)
    totals = period_totals(request.user, start, end)

    accounts_total = sum(
        (account.balance for account in request.user.accounts.all()), 0
    )
    base_accounts = request.user.accounts.filter(
        is_active=True
    ).select_related("bank")
    card_accounts = list(
        base_accounts.filter(type=Account.Type.CARD)[:6]
    )
    cash_accounts = list(
        base_accounts.filter(type=Account.Type.CASH)[:6]
    )
    other_accounts = list(
        base_accounts.filter(
            type__in=[Account.Type.BANK_ACCOUNT, Account.Type.OTHER]
        )[:6]
    )

    deposits = list(
        Deposit.objects.filter(user=request.user, status=Deposit.Status.ACTIVE)
        .select_related("account__bank")
        .prefetch_related("terms")
    )
    for deposit in deposits:
        term = deposit.current_term
        deposit.next_close = term.end_date if term else None
        deposit.days_left = (
            (deposit.next_close - today).days
            if deposit.next_close
            else None
        )
        deposit.is_soon = (
            deposit.days_left is not None and deposit.days_left <= 3
        )
    deposits.sort(key=lambda d: (d.next_close or date.max, d.pk))

    savings_accounts = list(
        request.user.accounts.filter(
            is_active=True,
            type=Account.Type.SAVINGS,
            savings__isnull=False,
        )
        .select_related("bank", "savings")
        .prefetch_related("savings__payouts")
    )
    for savings_account in savings_accounts:
        savings_account.next_payout = savings_next_payout(savings_account.savings)
        savings_account.days_to_payout = (
            (savings_account.next_payout - today).days
            if savings_account.next_payout
            else None
        )
        savings_account.is_soon = (
            savings_account.days_to_payout is not None
            and savings_account.days_to_payout <= 3
        )
    savings_accounts.sort(key=lambda a: (a.next_payout, a.pk))

    return render(
        request,
        "dashboard.html",
        {
            "period": start,
            "totals": totals,
            "card_accounts": card_accounts,
            "cash_accounts": cash_accounts,
            "other_accounts": other_accounts,
            "accounts_total": accounts_total,
            "deposits": deposits[:6],
            "savings_accounts": savings_accounts[:6],
            "budgets": budget_rows(request.user, start),
            "recent": request.user.transactions.select_related(
                "account", "category", "subcategory"
            )[:15],
        },
    )
