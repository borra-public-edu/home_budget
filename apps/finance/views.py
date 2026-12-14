"""Представления финансов: счета, категории, операции, переводы."""
from datetime import date, datetime
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, ProtectedError
from django.shortcuts import get_object_or_404, redirect, render

from .forms import AccountForm, BankForm, CategoryForm, TransactionForm, TransferForm
from .models import Account, Bank, Category, Transaction, Transfer
from .services import account_balance_history, month_bounds


def _get_account(request, pk) -> Account:
    return get_object_or_404(Account, pk=pk, user=request.user)


def _get_bank(request, pk) -> Bank:
    return get_object_or_404(Bank, pk=pk, user=request.user)


def _get_category(request, pk) -> Category:
    return get_object_or_404(Category, pk=pk, user=request.user)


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

    status = request.GET.get("status", "")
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


# --- Операции ------------------------------------------------------------


@login_required
def transaction_list(request):
    transactions = request.user.transactions.select_related("account", "category")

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
