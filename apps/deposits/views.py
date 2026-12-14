"""Представления вкладов."""
from datetime import date
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from .forms import DepositCloseForm, DepositCreateForm, DepositIncomeForm, DepositProlongForm
from .models import Deposit
from .services import (
    TERM_NOT_FINISHED_ERROR,
    close_deposit,
    deposit_analytics,
    interest_amount,
    pending_income,
    prolong_deposit,
    set_accrued_interest,
)


def _get_deposit(request, pk) -> Deposit:
    return get_object_or_404(
        Deposit.objects.select_related("account__bank"), pk=pk, user=request.user
    )


@login_required
def deposit_list(request):
    status = request.GET.get("status", "active")
    deposits = list(
        Deposit.objects.filter(user=request.user)
        .select_related("account__bank")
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


def _detail_context(deposit: Deposit, income_form=None) -> dict:
    terms = deposit.terms.order_by("start_date")
    term = deposit.current_term
    expected = (
        interest_amount(deposit.account.balance, term.interest_rate, term.days)
        if term
        else 0
    )
    return {
        "deposit": deposit,
        "terms": terms,
        "term": term,
        "expected": expected,
        "income_form": (
            income_form
            if income_form is not None
            else DepositIncomeForm(deposit=deposit)
        ),
    }


@login_required
def deposit_detail(request, pk):
    deposit = _get_deposit(request, pk)
    return render(
        request, "deposits/deposit_detail.html", _detail_context(deposit)
    )


@login_required
def deposit_income(request, pk):
    deposit = _get_deposit(request, pk)
    if request.method != "POST":
        return redirect("deposits:detail", pk=deposit.pk)

    form = DepositIncomeForm(request.POST, deposit=deposit)
    if form.is_valid():
        try:
            amount = set_accrued_interest(
                deposit, form.cleaned_data["accrued_interest"]
            )
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"Доход по вкладу сохранён: {amount} ₽.")
        return redirect("deposits:detail", pk=deposit.pk)

    messages.error(request, "Доход не сохранён: проверьте сумму и повторите.")
    return render(
        request, "deposits/deposit_detail.html", _detail_context(deposit, form)
    )


@login_required
def deposit_prolong(request, pk):
    deposit = _get_deposit(request, pk)
    if deposit.status != Deposit.Status.ACTIVE:
        messages.error(request, "Продлить можно только активный вклад.")
        return redirect("deposits:detail", pk=deposit.pk)

    term = deposit.current_term
    if term and date.today() < term.end_date:
        messages.error(request, TERM_NOT_FINISHED_ERROR)
        return redirect("deposits:detail", pk=deposit.pk)

    form = DepositProlongForm(request.POST or None, deposit=deposit)
    if request.method == "POST" and form.is_valid():
        new_term, accrued = prolong_deposit(
            deposit,
            form.cleaned_data["new_rate"],
            form.cleaned_data["new_end_date"],
        )
        messages.success(
            request,
            f"Вклад продлён до {new_term.end_date:%d.%m.%Y}. "
            f"Начислено процентов: {accrued} ₽.",
        )
        return redirect("deposits:detail", pk=deposit.pk)
    return render(
        request,
        "deposits/deposit_prolong.html",
        {
            "deposit": deposit,
            "term": term,
            "form": form,
            "income": pending_income(deposit, term),
        },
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

    term = deposit.current_term
    if not early and term and date.today() < term.end_date:
        messages.error(request, TERM_NOT_FINISHED_ERROR)
        return redirect("deposits:detail", pk=deposit.pk)

    form = DepositCloseForm(request.POST or None, deposit=deposit, early=early)
    if request.method == "POST" and form.is_valid():
        interest = close_deposit(
            deposit,
            target_account=form.cleaned_data["target_account"],
            early=early,
            income=form.cleaned_data.get("income"),
        )
        if early:
            if interest > 0:
                messages.success(
                    request,
                    f"Вклад закрыт досрочно. Начислено процентов: {interest} ₽.",
                )
            else:
                messages.success(
                    request, "Вклад закрыт досрочно. Доход не начислен."
                )
        else:
            messages.success(request, f"Вклад закрыт. Начислено процентов: {interest} ₽.")
        return redirect("deposits:detail", pk=deposit.pk)

    return render(
        request,
        "deposits/deposit_close.html",
        {
            "deposit": deposit,
            "term": term,
            "form": form,
            "early": early,
            "income": Decimal("0.00") if early else pending_income(deposit),
        },
    )


@login_required
def deposit_report(request):
    return render(
        request,
        "deposits/analytics.html",
        {"data": deposit_analytics(request.user)},
    )
