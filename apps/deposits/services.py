"""Бизнес-логика вкладов: проценты, пролонгация, закрытие, аналитика."""
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Q, Sum

from apps.finance.models import Category, Transaction, Transfer

from .models import Deposit

MONEY = Decimal("0.01")
INTEREST_CATEGORY = "Проценты по вкладам"
# Ставка дохода при досрочном закрытии по умолчанию — 0,01% годовых.
EARLY_INCOME_RATE = Decimal("0.01")
TERM_NOT_FINISHED_ERROR = "Срок вклада ещё не окончен."


def default_early_income(balance: Decimal, days: int) -> Decimal:
    """Доход при досрочном закрытии по умолчанию.

    Ставка 0,01% годовых за фактическое число прошедших дней:
    `сумма × 0,01% / 365 × дни`.
    """
    if balance is None or balance <= 0 or days is None or days <= 0:
        return Decimal("0.00")
    value = (
        balance * EARLY_INCOME_RATE / Decimal("100") / Decimal("365")
        * Decimal(days)
    )
    return value.quantize(MONEY, rounding=ROUND_HALF_UP)


def interest_amount(amount: Decimal, rate: Decimal, days: int) -> Decimal:
    """Проценты за срок: сумма × ставка/100 × дни/365."""
    if days <= 0 or amount <= 0 or rate <= 0:
        return Decimal("0.00")
    value = amount * rate / Decimal("100") * Decimal(days) / Decimal("365")
    return value.quantize(MONEY, rounding=ROUND_HALF_UP)


def pending_income(deposit: Deposit, term=None) -> Decimal:
    """Доход текущего срока: ручное значение или расчёт по формуле."""
    term = term or deposit.current_term
    if term is None:
        return Decimal("0.00")
    if term.accrued_interest > 0 or term.income_edited:
        return term.accrued_interest
    return interest_amount(deposit.balance, term.interest_rate, term.days)


def accrue_interest(deposit: Deposit, term=None) -> Decimal:
    """Начисляет и зачисляет проценты на счёт вклада. Повторно не начисляет."""
    term = term or deposit.current_term
    if term is None:
        return Decimal("0.00")
    if term.accrued_interest > 0 or term.income_edited:
        return term.accrued_interest

    interest = pending_income(deposit, term)
    if interest > 0:
        category, _ = Category.objects.get_or_create(
            user_id=deposit.user_id,
            name=INTEREST_CATEGORY,
            kind=Category.Kind.INCOME,
        )
        Transaction.objects.create(
            user_id=deposit.user_id,
            account=deposit.account,
            category=category,
            kind=Category.Kind.INCOME,
            amount=interest,
            date=term.end_date,
            comment=_interest_comment(deposit),
        )
    term.accrued_interest = interest
    term.save(update_fields=["accrued_interest"])
    return interest


def _interest_comment(deposit: Deposit) -> str:
    """Комментарий дохода: название и номер вклада, а не банк."""
    return f"Проценты по вкладу «{deposit.account.display_name}»"


def _legacy_interest_comment(deposit: Deposit) -> str:
    """Старый формат комментария (с банком) — для поиска прежних операций."""
    return f"Проценты по вкладу «{deposit.bank}»"


def _interest_transaction(deposit: Deposit, term):
    """Находит доходную операцию по процентам текущего срока, если она есть."""
    return (
        Transaction.objects.filter(
            user_id=deposit.user_id,
            account_id=deposit.account_id,
            kind=Category.Kind.INCOME,
            category__name=INTEREST_CATEGORY,
            date=term.end_date,
        )
        .filter(
            Q(comment=_interest_comment(deposit))
            | Q(comment=_legacy_interest_comment(deposit))
        )
        .order_by("id")
        .first()
    )


@transaction.atomic
def set_accrued_interest(deposit: Deposit, amount: Decimal) -> Decimal:
    """Сохраняет фактическую сумму дохода и корректирует доходную операцию.

    Если доход ещё не был начислен, создаётся операция дохода на счёт вклада.
    При нуле операция удаляется, а начисление обнуляется.
    """
    term = deposit.current_term
    if term is None:
        raise ValueError("У вклада нет срока.")
    if deposit.status == Deposit.Status.CLOSED_EARLY:
        raise ValueError("Для вклада, закрытого досрочно, доход не начисляется.")

    amount = Decimal(amount).quantize(MONEY, rounding=ROUND_HALF_UP)
    if amount < 0:
        raise ValueError("Доход не может быть отрицательным.")

    income = _interest_transaction(deposit, term)
    if amount > 0:
        category, _ = Category.objects.get_or_create(
            user_id=deposit.user_id,
            name=INTEREST_CATEGORY,
            kind=Category.Kind.INCOME,
        )
        if income is None:
            Transaction.objects.create(
                user_id=deposit.user_id,
                account=deposit.account,
                category=category,
                kind=Category.Kind.INCOME,
                amount=amount,
                date=term.end_date,
                comment=_interest_comment(deposit),
            )
        else:
            income.amount = amount
            income.comment = _interest_comment(deposit)
            income.save(update_fields=["amount", "comment"])
    elif income is not None:
        income.delete()

    term.accrued_interest = amount
    term.income_edited = True
    term.save(update_fields=["accrued_interest", "income_edited"])
    return amount


@transaction.atomic
def prolong_deposit(
    deposit: Deposit,
    new_rate: Decimal | None = None,
    new_end_date: date | None = None,
):
    """Закрывает текущий срок и открывает новый.

    Новый срок начинается в дату окончания предыдущего. Дату закрытия можно
    задать явно; по умолчанию сохраняется прежнее число дней. Проценты
    за истёкший срок зачисляются на счёт вклада.
    """
    if deposit.status != Deposit.Status.ACTIVE:
        raise ValueError("Продлить можно только активный вклад.")
    old_term = deposit.current_term
    if old_term is None:
        raise ValueError("У вклада нет срока.")
    if date.today() < old_term.end_date:
        raise ValueError(TERM_NOT_FINISHED_ERROR)

    new_start = old_term.end_date
    if new_end_date is not None:
        term_days = (new_end_date - new_start).days
        if term_days <= 0:
            raise ValueError(
                "Новая дата закрытия должна быть позже окончания текущего срока."
            )
        new_end = new_end_date
    else:
        term_days = deposit.term_days or old_term.days
        new_end = new_start + timedelta(days=term_days)
    rate = old_term.interest_rate if new_rate is None else new_rate

    accrued = accrue_interest(deposit, old_term)
    start_balance = deposit.account.balance

    new_term = deposit.terms.create(
        start_date=new_start,
        end_date=new_end,
        interest_rate=rate,
        start_balance=start_balance,
    )
    deposit.term_days = term_days
    deposit.save(update_fields=["term_days"])
    return new_term, accrued


@transaction.atomic
def close_deposit(
    deposit: Deposit,
    target_account=None,
    early: bool = False,
    close_date: date | None = None,
    income: Decimal | None = None,
) -> Decimal:
    """Закрывает вклад и переводит его деньги на target_account.

    При закрытии по окончании срока доход рассчитывается по ставке. При
    досрочном закрытии доход задаётся вручную: по умолчанию 0.01 ₽, можно
    указать свою сумму или 0, если проценты не начисляются.
    """
    if deposit.status != Deposit.Status.ACTIVE:
        raise ValueError("Закрыть можно только активный вклад.")
    term = deposit.current_term
    if term is None:
        raise ValueError("У вклада нет срока.")
    if not early and date.today() < term.end_date:
        raise ValueError(TERM_NOT_FINISHED_ERROR)

    closed_at = close_date or (date.today() if early else term.end_date)
    interest = Decimal("0.00")
    if early:
        term.closed_early = True
        days_elapsed = (closed_at - term.start_date).days
        income = (
            default_early_income(deposit.account.balance, days_elapsed)
            if income is None
            else Decimal(income)
        ).quantize(MONEY, rounding=ROUND_HALF_UP)
        if income < 0:
            raise ValueError("Доход не может быть отрицательным.")
        existing = _interest_transaction(deposit, term)
        if income > 0:
            category, _ = Category.objects.get_or_create(
                user_id=deposit.user_id,
                name=INTEREST_CATEGORY,
                kind=Category.Kind.INCOME,
            )
            if existing is None:
                Transaction.objects.create(
                    user_id=deposit.user_id,
                    account=deposit.account,
                    category=category,
                    kind=Category.Kind.INCOME,
                    amount=income,
                    date=closed_at,
                    comment=_interest_comment(deposit),
                )
            else:
                existing.amount = income
                existing.date = closed_at
                existing.comment = _interest_comment(deposit)
                existing.save(update_fields=["amount", "date", "comment"])
        elif existing is not None:
            existing.delete()
        term.accrued_interest = income
        term.income_edited = True
        interest = income
    else:
        interest = accrue_interest(deposit, term)

    if target_account is not None and deposit.account.balance > 0:
        Transfer.objects.create(
            user_id=deposit.user_id,
            from_account=deposit.account,
            to_account=target_account,
            amount=deposit.account.balance,
            date=closed_at,
            comment=f"Возврат вклада «{deposit.account.display_name}»",
        )

    term.save(update_fields=["closed_early", "accrued_interest", "income_edited"])
    deposit.status = Deposit.Status.CLOSED_EARLY if early else Deposit.Status.CLOSED
    deposit.closed_at = closed_at
    deposit.save(update_fields=["status", "closed_at"])
    deposit.account.is_active = False
    deposit.account.save(update_fields=["is_active"])
    return interest


MONTH_LABELS = [
    "Янв",
    "Фев",
    "Мар",
    "Апр",
    "Май",
    "Июн",
    "Июл",
    "Авг",
    "Сен",
    "Окт",
    "Ноя",
    "Дек",
]


def _terms_interest(deposit: Deposit, exclude_term_id=None) -> Decimal:
    """Сумма начисленных процентов по всем срокам вклада (кроме указанного)."""
    return sum(
        (
            term.accrued_interest
            for term in deposit.terms.all()
            if exclude_term_id is None or term.pk != exclude_term_id
        ),
        Decimal("0.00"),
    )


def _actual_closure_amounts(deposit: Deposit) -> tuple[Decimal, Decimal]:
    """Фактические сумма возврата и проценты закрытого вклада."""
    term = deposit.current_term
    # Для пролонгированных вкладов предыдущие проценты уже капитализированы
    # в теле вклада, поэтому в строке «Проценты» учитываем все сроки.
    interest = _terms_interest(deposit).quantize(
        MONEY, rounding=ROUND_HALF_UP
    )
    current_interest = (
        term.accrued_interest if term else Decimal("0.00")
    ).quantize(MONEY, rounding=ROUND_HALF_UP)
    transfer = None
    if deposit.closed_at:
        transfers = Transfer.objects.filter(
            user_id=deposit.user_id,
            from_account_id=deposit.account_id,
            date=deposit.closed_at,
        ).order_by("-id")
        expected_comment = f"Возврат вклада «{deposit.account.display_name}»"
        transfer = next(
            (item for item in transfers if item.comment == expected_comment),
            None,
        )
        if transfer is None:
            transfer = transfers.first()
    if transfer is not None:
        total = transfer.amount
    else:
        start_balance = (
            term.start_balance
            if term and term.start_balance > 0
            else deposit.account.initial_balance
        )
        total = (start_balance or Decimal("0.00")) + current_interest
    return total.quantize(MONEY, rounding=ROUND_HALF_UP), interest


def _add_to_bucket(buckets: dict, event_date: date | None, key: str, amount: Decimal) -> None:
    """Добавляет сумму в месячный столбец выбранного года, если год входит в график."""
    if event_date is None or event_date.year not in buckets:
        return
    bucket = buckets[event_date.year]
    bucket[key][event_date.month - 1] += amount.quantize(
        MONEY, rounding=ROUND_HALF_UP
    )


def deposit_closure_charts(user, today: date | None = None) -> list[dict]:
    """Помесячное распределение закрытий и процентов по вкладам.

    Проценты каждого срока попадают в месяц их начисления (окончания срока, а
    при досрочном закрытии — месяц закрытия). Сумма «тело + проценты» попадает
    в месяц фактического закрытия вклада или ожидаемого закрытия текущего срока
    активного вклада.
    """
    today = today or date.today()
    years = [today.year, today.year + 1]
    buckets = {
        year: {
            "year": year,
            "labels": list(MONTH_LABELS),
            "total": [Decimal("0.00") for _ in range(12)],
            "interest": [Decimal("0.00") for _ in range(12)],
        }
        for year in years
    }

    deposits = list(
        Deposit.objects.filter(user=user)
        .select_related("account")
        .prefetch_related("terms")
    )
    for deposit in deposits:
        terms = sorted(
            deposit.terms.all(), key=lambda item: (item.start_date, item.id)
        )
        if not terms:
            continue
        current_term = terms[-1]

        if deposit.status == Deposit.Status.ACTIVE:
            balance = deposit.account.balance
            expected_current = interest_amount(
                balance, current_term.interest_rate, current_term.days
            )
            for term in terms[:-1]:
                if term.accrued_interest:
                    _add_to_bucket(
                        buckets,
                        term.end_date,
                        "interest",
                        term.accrued_interest,
                    )
            if current_term.end_date.year in buckets:
                _add_to_bucket(
                    buckets,
                    current_term.end_date,
                    "interest",
                    expected_current,
                )
                total = (balance + expected_current).quantize(
                    MONEY, rounding=ROUND_HALF_UP
                )
                _add_to_bucket(
                    buckets, current_term.end_date, "total", total
                )
        else:
            if deposit.closed_at is None:
                continue
            for term in terms:
                if not term.accrued_interest:
                    continue
                event_date = (
                    deposit.closed_at
                    if term.closed_early and deposit.closed_at
                    else term.end_date
                )
                _add_to_bucket(
                    buckets,
                    event_date,
                    "interest",
                    term.accrued_interest,
                )
            total, _ = _actual_closure_amounts(deposit)
            _add_to_bucket(buckets, deposit.closed_at, "total", total)

    charts = []
    for year in years:
        bucket = buckets[year]
        charts.append(
            {
                "year": year,
                "labels": bucket["labels"],
                "total": [
                    float(value.quantize(MONEY, rounding=ROUND_HALF_UP))
                    for value in bucket["total"]
                ],
                "interest": [
                    float(value.quantize(MONEY, rounding=ROUND_HALF_UP))
                    for value in bucket["interest"]
                ],
            }
        )
    return charts


def deposit_analytics(user) -> dict:
    """Сводка по активным вкладам пользователя."""
    deposits = list(
        Deposit.objects.filter(user=user, status=Deposit.Status.ACTIVE)
        .select_related("account__bank")
        .prefetch_related("terms")
    )
    rows = []
    total = Decimal("0.00")
    expected = Decimal("0.00")
    weighted = Decimal("0.00")
    by_bank: dict[str, Decimal] = {}

    for deposit in deposits:
        term = deposit.current_term
        balance = deposit.account.balance
        total += balance
        bank_name = deposit.bank.name
        by_bank[bank_name] = by_bank.get(bank_name, Decimal("0.00")) + balance
        if term:
            income = interest_amount(balance, term.interest_rate, term.days)
            expected += income
            weighted += balance * term.interest_rate
        rows.append(
            {
                "deposit": deposit,
                "term": term,
                "balance": balance,
                "expected_income": (
                    interest_amount(balance, term.interest_rate, term.days)
                    if term
                    else Decimal("0.00")
                ),
            }
        )

    rows.sort(key=lambda r: (r["term"].end_date if r["term"] else date.max))
    average_rate = (weighted / total) if total else Decimal("0.00")

    return {
        "rows": rows,
        "count": len(rows),
        "total": total,
        "expected_income": expected,
        "average_rate": average_rate.quantize(Decimal("0.01")),
        "by_bank": sorted(by_bank.items(), key=lambda item: -item[1]),
        "nearest": rows[:5],
        "closure_charts": deposit_closure_charts(user),
    }
