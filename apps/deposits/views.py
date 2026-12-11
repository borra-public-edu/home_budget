"""Представления вкладов."""
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from .forms import DepositCloseForm, DepositCreateForm, DepositProlongForm
from .models import Deposit
from .services import (
    close_deposit,
    deposit_analytics,
    interest_amount,
    prolong_deposit,
)


def _get_deposit(request, pk) -> Deposit:
    return get_object_or_404(
        Deposit.objects.select_related("account", "bank"), pk=pk, user=request.user
    )


@login_required
def deposit_list(request):
    status = request.GET.get("status", "active")
    deposits = list(
        Deposit.objects.filter(user=request.user)
        .select_related("account", "bank")
        .prefetch_related("terms")
    )
    if status == "closed":
        deposits = [d for d in deposits if d.status != Deposit.Status.ACTIVE]
    elif status != "all":
        deposits = [d for d in deposits if d.status == Deposit.Status.ACTIVE]

    deposits.sort(
        key=lambda d: (
            d.current_term.end_date if d.current_term else date.max,
            d.bank.name,
        )
    )
    return render(
        request,
        "deposits/deposit_list.html",
        {"deposits": deposits, "status": status},
    )


@login_required
def deposit_create(request):
    form = DepositCreateForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        deposit = form.save()
        messages.success(request, "Вклад добавлен.")
        return redirect("deposits:detail", pk=deposit.pk)
    return render(
        request,
        "deposits/deposit_form.html",
        {"form": form, "title": "Новый вклад"},
    )


@login_required
def deposit_detail(request, pk):
    deposit = _get_deposit(request, pk)
    terms = deposit.terms.order_by("start_date")
    term = deposit.current_term
    expected = (
        interest_amount(deposit.account.balance, term.interest_rate, term.days)
        if term
        else 0
    )
    return render(
        request,
        "deposits/deposit_detail.html",
        {"deposit": deposit, "terms": terms, "term": term, "expected": expected},
    )


@login_required
def deposit_prolong(request, pk):
    deposit = _get_deposit(request, pk)
    if deposit.status != Deposit.Status.ACTIVE:
        messages.error(request, "Продлить можно только активный вклад.")
        return redirect("deposits:detail", pk=deposit.pk)

    term = deposit.current_term
    form = DepositProlongForm(request.POST or None, deposit=deposit)
    if request.method == "POST" and form.is_valid():
        new_term, accrued = prolong_deposit(deposit, form.cleaned_data["new_rate"])
        messages.success(
            request,
            f"Вклад продлён до {new_term.end_date:%d.%m.%Y}. "
            f"Начислено процентов: {accrued} ₽.",
        )
        return redirect("deposits:detail", pk=deposit.pk)
    return render(
        request,
        "deposits/deposit_prolong.html",
        {"deposit": deposit, "term": term, "form": form},
    )


@login_required
def deposit_close(request, pk):
    return _close(request, pk, early=False)


@login_required
def deposit_close_early(request, pk):
    return _close(request, pk, early=True)


def _close(request, pk, early: bool):
    deposit = _get_deposit(request, pk)
    if deposit.status != Deposit.Status.ACTIVE:
        messages.error(request, "Закрыть можно только активный вклад.")
        return redirect("deposits:detail", pk=deposit.pk)

    form = DepositCloseForm(request.POST or None, deposit=deposit)
    if request.method == "POST" and form.is_valid():
        interest = close_deposit(
            deposit,
            target_account=form.cleaned_data["target_account"],
            early=early,
        )
        if early:
            messages.success(request, "Вклад закрыт досрочно. Проценты не начислены.")
        else:
            messages.success(request, f"Вклад закрыт. Начислено процентов: {interest} ₽.")
        return redirect("deposits:detail", pk=deposit.pk)

    return render(
        request,
        "deposits/deposit_close.html",
        {
            "deposit": deposit,
            "term": deposit.current_term,
            "form": form,
            "early": early,
        },
    )


@login_required
def deposit_report(request):
    return render(
        request,
        "deposits/analytics.html",
        {"data": deposit_analytics(request.user)},
    )
