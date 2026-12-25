"""Представления финансов: счета, категории, операции, переводы."""
from datetime import date, datetime
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, ProtectedError
from django.shortcuts import get_object_or_404, redirect, render

from .forms import (
    AccountForm,
    BankForm,
    CategoryForm,
    SavingsAccountForm,
    SavingsPayoutForm,
    SavingsRateForm,
    SubcategoryForm,
    TransactionForm,
    TransferForm,
)
from .models import Account, Bank, Category, Subcategory, Transaction, Transfer
from .services import (
    account_balance_history,
    calculate_savings_income,
    current_rate,
    month_bounds,
    pay_savings_interest,
    savings_current_period,
    savings_next_payout,
    set_savings_rate,
)


def _get_account(request, pk) -> Account:
    return get_object_or_404(Account, pk=pk, user=request.user)


def _get_bank(request, pk) -> Bank:
    return get_object_or_404(Bank, pk=pk, user=request.user)


def _get_category(request, pk) -> Category:
    return get_object_or_404(Category, pk=pk, user=request.user)


def _get_subcategory(request, pk) -> Subcategory:
    return get_object_or_404(
        Subcategory.objects.select_related("category"),
        pk=pk,
        user=request.user,
    )


def _get_transaction(request, pk) -> Transaction:
    return get_object_or_404(Transaction, pk=pk, user=request.user)


# --- Счета ---------------------------------------------------------------


@login_required
def account_list(request):
    accounts = request.user.accounts.select_related("bank")

    account_type = request.GET.get("type", "")
    if account_type in {choice[0] for choice in Account.Type.choices}:
        accounts = accounts.filter(type=account_type)
    else:
        account_type = ""

    bank_id = request.GET.get("bank", "")
    if bank_id.isdigit():
        accounts = accounts.filter(bank_id=bank_id)
    else:
        bank_id = ""

    status = request.GET.get("status", "active")
    if status == "active":
        accounts = accounts.filter(is_active=True)
    elif status == "closed":
        accounts = accounts.filter(is_active=False)
    else:
        status = ""

    accounts = list(accounts)
    total = sum((account.balance for account in accounts), Decimal("0.00"))
    return render(
        request,
        "finance/account_list.html",
        {
            "accounts": accounts,
            "total": total,
            "banks": request.user.banks.all(),
            "account_types": Account.Type.choices,
            "account_type": account_type,
            "bank_id": bank_id,
            "status": status,
        },
    )


@login_required
def account_create(request):
    form = AccountForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Счёт создан.")
        return redirect("finance_accounts:list")
    return render(
        request,
        "finance/account_form.html",
        {"form": form, "title": "Новый счёт"},
    )


@login_required
def account_update(request, pk):
    account = _get_account(request, pk)
    form = AccountForm(request.user, request.POST or None, instance=account)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Счёт обновлён.")
        return redirect("finance_accounts:list")
    return render(
        request,
        "finance/account_form.html",
        {"form": form, "title": "Изменить счёт", "object": account},
    )


@login_required
def account_history(request, pk):
    account = _get_account(request, pk)
    return render(
        request,
        "finance/account_history.html",
        {
            "account": account,
            "history": account_balance_history(account),
        },
    )


@login_required
def account_delete(request, pk):
    account = _get_account(request, pk)
    if request.method == "POST":
        try:
            account.delete()
            messages.success(request, "Счёт удалён.")
        except ProtectedError:
            messages.error(
                request,
                "Нельзя удалить счёт: по нему есть операции, переводы или вклад. "
                "Сначала удалите связанные записи.",
            )
        return redirect("finance_accounts:list")
    return render(
        request, "finance/confirm_delete.html", {"object": account, "kind": "счёт"}
    )


# --- Накопительный счёт --------------------------------------------------


def _get_savings(request, pk):
    return get_object_or_404(
        Account.objects.select_related("bank", "savings"),
        pk=pk,
        user=request.user,
        type=Account.Type.SAVINGS,
    )


@login_required
def savings_list(request):
    status = request.GET.get("status", "active")
    accounts = list(
        Account.objects.filter(user=request.user, type=Account.Type.SAVINGS)
        .select_related("bank", "savings")
        .prefetch_related("savings__rates", "savings__payouts")
    )
    if status == "closed":
        accounts = [account for account in accounts if not account.is_active]
    elif status != "all":
        accounts = [account for account in accounts if account.is_active]
    else:
        status = "all"
    if status not in {"active", "closed", "all"}:
        status = "active"
        accounts = [account for account in accounts if account.is_active]

    for account in accounts:
        account.savings_current_rate = current_rate(account.savings)

    accounts.sort(key=lambda a: (a.bank.name if a.bank else "", a.name, a.pk))
    return render(
        request,
        "finance/savings_list.html",
        {"accounts": accounts, "status": status},
    )


@login_required
def savings_create(request):
    form = SavingsAccountForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        account = form.save()
        messages.success(request, "Накопительный счёт создан.")
        return redirect("finance_accounts:savings_detail", pk=account.pk)
    return render(
        request,
        "finance/savings_form.html",
        {"form": form, "title": "Новый накопительный счёт"},
    )


def _savings_context(request, account, payout_form=None, rate_form=None):
    savings = account.savings
    period = savings_current_period(savings)
    calculated = None
    if period:
        calculated = calculate_savings_income(
            savings, period["period_start"], period["period_end"]
        )
    if payout_form is None and period:
        payout_form = SavingsPayoutForm(calculated=calculated)
    if rate_form is None:
        rate_form = SavingsRateForm(savings=savings)
    initial_rate = (
        savings.rates.order_by("effective_date", "id").values_list("rate", flat=True).first()
    )
    return {
        "account": account,
        "savings": savings,
        "period": period,
        "calculated": calculated,
        "payout_form": payout_form,
        "rate_form": rate_form,
        "current_rate": current_rate(savings),
        "initial_rate": initial_rate,
        "next_payout": savings_next_payout(savings),
        "rates": savings.rates.order_by("-effective_date", "-id"),
        "payouts": savings.payouts.select_related("transaction").order_by(
            "-period_end", "-id"
        ),
    }


@login_required
def savings_detail(request, pk):
    account = _get_savings(request, pk)
    return render(
        request,
        "finance/savings_detail.html",
        _savings_context(request, account),
    )


@login_required
def savings_rate_set(request, pk):
    account = _get_savings(request, pk)
    if request.method != "POST":
        return redirect("finance_accounts:savings_detail", pk=account.pk)
    form = SavingsRateForm(request.POST, savings=account.savings)
    if form.is_valid():
        try:
            rate = set_savings_rate(
                account.savings,
                form.cleaned_data["rate"],
                form.cleaned_data["effective_date"],
            )
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(
                request,
                f"Ставка {rate.rate}% установлена с {rate.effective_date:%d.%m.%Y}.",
            )
        return redirect("finance_accounts:savings_detail", pk=account.pk)
    messages.error(request, "Ставка не сохранена: проверьте поля формы.")
    return render(
        request,
        "finance/savings_detail.html",
        _savings_context(request, account, rate_form=form),
    )


@login_required
def savings_payout(request, pk):
    account = _get_savings(request, pk)
    savings = account.savings
    period = savings_current_period(savings)
    if period is None:
        messages.error(request, "Расчётная дата выплаты ещё не наступила.")
        return redirect("finance_accounts:savings_detail", pk=account.pk)
    calculated = calculate_savings_income(
        savings, period["period_start"], period["period_end"]
    )
    if request.method != "POST":
        return render(
            request,
            "finance/savings_detail.html",
            _savings_context(request, account),
        )
    form = SavingsPayoutForm(request.POST, calculated=calculated)
    if form.is_valid():
        try:
            payout = pay_savings_interest(savings, form.cleaned_data["amount"])
        except ValueError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(
                request,
                f"Проценты начислены: {payout.amount:.2f} ₽ "
                f"за период {payout.period_start:%d.%m.%Y} — "
                f"{payout.period_end:%d.%m.%Y}.",
            )
        return redirect("finance_accounts:savings_detail", pk=account.pk)
    messages.error(request, "Выплата не выполнена: проверьте сумму дохода.")
    return render(
        request,
        "finance/savings_detail.html",
        _savings_context(request, account, payout_form=form),
    )


# --- Банки ---------------------------------------------------------------


@login_required
def bank_list(request):
    banks = request.user.banks.annotate(account_count=Count("accounts"))
    return render(request, "finance/bank_list.html", {"banks": banks})


@login_required
def bank_create(request):
    form = BankForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Банк добавлен.")
        return redirect("finance_banks:list")
    return render(
        request,
        "finance/bank_form.html",
        {"form": form, "title": "Новый банк"},
    )


@login_required
def bank_update(request, pk):
    bank = _get_bank(request, pk)
    form = BankForm(request.user, request.POST or None, instance=bank)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Банк обновлён.")
        return redirect("finance_banks:list")
    return render(
        request,
        "finance/bank_form.html",
        {"form": form, "title": "Изменить банк", "object": bank},
    )


@login_required
def bank_delete(request, pk):
    bank = _get_bank(request, pk)
    if request.method == "POST":
        try:
            bank.delete()
            messages.success(request, "Банк удалён.")
        except ProtectedError:
            messages.error(
                request,
                "Нельзя удалить банк: по нему есть счета. "
                "Сначала удалите или измените связанные счета.",
            )
        return redirect("finance_banks:list")
    return render(
        request, "finance/confirm_delete.html", {"object": bank, "kind": "банк"}
    )


# --- Категории -----------------------------------------------------------


@login_required
def category_list(request):
    categories = request.user.categories.all()

    kind = request.GET.get("kind", "")
    if kind in (Category.Kind.INCOME, Category.Kind.EXPENSE):
        categories = categories.filter(kind=kind)
    else:
        kind = ""

    status = request.GET.get("status", "")
    if status == "active":
        categories = categories.filter(is_archived=False)
    elif status == "archived":
        categories = categories.filter(is_archived=True)
    else:
        status = ""

    return render(
        request,
        "finance/category_list.html",
        {"categories": categories, "kind": kind, "status": status},
    )


@login_required
def category_create(request):
    form = CategoryForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Категория создана.")
        return redirect("finance_categories:list")
    return render(
        request,
        "finance/category_form.html",
        {"form": form, "title": "Новая категория"},
    )


@login_required
def category_update(request, pk):
    category = _get_category(request, pk)
    form = CategoryForm(request.user, request.POST or None, instance=category)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Категория обновлена.")
        return redirect("finance_categories:list")
    return render(
        request,
        "finance/category_form.html",
        {"form": form, "title": "Изменить категорию", "object": category},
    )


@login_required
def category_archive(request, pk):
    category = _get_category(request, pk)
    if request.method == "POST":
        category.is_archived = not category.is_archived
        category.save(update_fields=["is_archived"])
        state = "в архиве" if category.is_archived else "возвращена в работу"
        messages.success(request, f"Категория {state}.")
    return redirect("finance_categories:list")


@login_required
def subcategory_list(request):
    subcategories = request.user.subcategories.select_related("category")
    return render(
        request,
        "finance/subcategory_list.html",
        {"subcategories": subcategories},
    )


@login_required
def subcategory_create(request):
    form = SubcategoryForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Подкатегория добавлена.")
        return redirect("finance_categories:subcategory_list")
    return render(
        request,
        "finance/subcategory_form.html",
        {"form": form, "title": "Новая подкатегория"},
    )


@login_required
def subcategory_update(request, pk):
    subcategory = _get_subcategory(request, pk)
    form = SubcategoryForm(
        request.user, request.POST or None, instance=subcategory
    )
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Подкатегория обновлена.")
        return redirect("finance_categories:subcategory_list")
    return render(
        request,
        "finance/subcategory_form.html",
        {
            "form": form,
            "title": "Изменить подкатегорию",
            "object": subcategory,
        },
    )


@login_required
def subcategory_delete(request, pk):
    subcategory = _get_subcategory(request, pk)
    if request.method == "POST":
        try:
            subcategory.delete()
            messages.success(request, "Подкатегория удалена.")
        except ProtectedError:
            messages.error(
                request,
                "Нельзя удалить подкатегорию: по ней есть операции. "
                "Сначала удалите или измените связанные операции.",
            )
        return redirect("finance_categories:subcategory_list")
    return render(
        request,
        "finance/confirm_delete.html",
        {"object": subcategory, "kind": "подкатегорию"},
    )


# --- Операции ------------------------------------------------------------


@login_required
def transaction_list(request):
    transactions = request.user.transactions.select_related(
        "account", "category", "subcategory"
    )

    month = request.GET.get("month", "")
    if month:
        try:
            parsed = datetime.strptime(month, "%Y-%m").date()
            start, end = month_bounds(parsed)
            transactions = transactions.filter(date__gte=start, date__lte=end)
        except ValueError:
            month = ""
    kind = request.GET.get("kind", "")
    if kind in (Transaction.Kind.INCOME, Transaction.Kind.EXPENSE):
        transactions = transactions.filter(kind=kind)
    else:
        kind = ""

    account_id = request.GET.get("account", "")
    if account_id.isdigit():
        transactions = transactions.filter(account_id=account_id)

    paginator = Paginator(transactions, 50)
    page = paginator.get_page(request.GET.get("page"))

    return render(
        request,
        "finance/transaction_list.html",
        {
            "page": page,
            "accounts": request.user.accounts.all(),
            "month": month,
            "kind": kind,
            "account_id": account_id,
            "today": date.today(),
        },
    )


@login_required
def transaction_create(request):
    form = TransactionForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Операция добавлена.")
        return redirect("finance_operations:list")
    return render(
        request,
        "finance/transaction_form.html",
        {"form": form, "title": "Новая операция"},
    )


@login_required
def transaction_update(request, pk):
    transaction = _get_transaction(request, pk)
    form = TransactionForm(request.user, request.POST or None, instance=transaction)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Операция обновлена.")
        return redirect("finance_operations:list")
    return render(
        request,
        "finance/transaction_form.html",
        {"form": form, "title": "Изменить операцию", "object": transaction},
    )


@login_required
def transaction_delete(request, pk):
    transaction = _get_transaction(request, pk)
    if request.method == "POST":
        transaction.delete()
        messages.success(request, "Операция удалена.")
        return redirect("finance_operations:list")
    return render(
        request,
        "finance/confirm_delete.html",
        {"object": transaction, "kind": "операцию"},
    )


# --- Переводы ------------------------------------------------------------


@login_required
def transfer_list(request):
    transfers = request.user.transfers.select_related("from_account", "to_account")
    paginator = Paginator(transfers, 50)
    page = paginator.get_page(request.GET.get("page"))
    return render(request, "finance/transfer_list.html", {"page": page})


@login_required
def transfer_create(request):
    form = TransferForm(request.user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Перевод выполнен.")
        return redirect("finance_operations:transfers")
    return render(
        request,
        "finance/transfer_form.html",
        {"form": form, "title": "Новый перевод"},
    )
