"""Представления бюджетов."""
from datetime import date, datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from .forms import BudgetForm
from .models import Budget
from .services import budget_rows


def _period_from_request(request) -> date:
    value = request.GET.get("month") or request.POST.get("month")
    if value:
        try:
            parsed = datetime.strptime(value, "%Y-%m").date()
            return date(parsed.year, parsed.month, 1)
        except ValueError:
            pass
    today = date.today()
    return date(today.year, today.month, 1)


def _budget(request, pk) -> Budget:
    return get_object_or_404(Budget, pk=pk, user=request.user)


@login_required
def budget_list(request):
    period = _period_from_request(request)
    rows = budget_rows(request.user, period)
    return render(
        request,
        "budgets/budget_list.html",
        {
            "rows": rows,
            "period": period,
            "total_limit": sum((row["budget"].limit_amount for row in rows), 0),
            "total_spent": sum((row["spent"] for row in rows), 0),
        },
    )


@login_required
def budget_create(request):
    form = BudgetForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        budget = form.save()
        messages.success(request, "Бюджет сохранён.")
        return redirect(f"/budgets/?month={budget.period:%Y-%m}")
    return render(
        request,
        "budgets/budget_form.html",
        {"form": form, "title": "Новый бюджет"},
    )


@login_required
def budget_update(request, pk):
    budget = _budget(request, pk)
    form = BudgetForm(request.user, request.POST or None, instance=budget)
    if request.method == "POST" and form.is_valid():
        budget = form.save()
        messages.success(request, "Бюджет обновлён.")
        return redirect(f"/budgets/?month={budget.period:%Y-%m}")
    return render(
        request,
        "budgets/budget_form.html",
        {"form": form, "title": "Изменить бюджет", "object": budget},
    )


@login_required
def budget_delete(request, pk):
    budget = _budget(request, pk)
    if request.method == "POST":
        month = f"{budget.period:%Y-%m}"
        budget.delete()
        messages.success(request, "Бюджет удалён.")
        return redirect(f"/budgets/?month={month}")
    return render(
        request,
        "finance/confirm_delete.html",
        {"object": budget, "kind": "бюджет"},
    )
