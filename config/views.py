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
    accounts = list(
        request.user.accounts.filter(is_active=True)
        .exclude(type=Account.Type.DEPOSIT)
        .select_related("bank")
    )

    deposits = list(
        Deposit.objects.filter(user=request.user, status=Deposit.Status.ACTIVE)
        .select_related("account__bank")
        .prefetch_related("terms")
    )
    deposits.sort(
        key=lambda d: (d.current_term.end_date if d.current_term else date.max)
    )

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
    savings_accounts.sort(key=lambda a: (a.next_payout, a.pk))

    return render(
        request,
        "dashboard.html",
        {
            "period": start,
            "totals": totals,
            "accounts": accounts[:10],
            "accounts_total": accounts_total,
            "deposits": deposits[:6],
            "savings_accounts": savings_accounts[:6],
            "budgets": budget_rows(request.user, start),
            "recent": request.user.transactions.select_related(
                "account", "category", "subcategory"
            )[:8],
        },
    )
