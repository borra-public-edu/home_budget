"""Модели вкладов: карточка вклада и сроки (пролонгации)."""
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.finance.models import Account, Bank

# Средняя длина календарного месяца (365,25 / 12) для перевода дней в месяцы.
AVERAGE_MONTH_DAYS = Decimal("30.4375")


def days_to_months(days: int) -> int:
    """Переводит срок в днях в целое число месяцев (округление до ближайшего)."""
    if days is None or days <= 0:
        return 0
    months = (Decimal(days) / AVERAGE_MONTH_DAYS).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    return max(1, int(months))


class Deposit(models.Model):
    """Карточка вклада, связанная со счётом типа «Вклад»."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Активен"
        CLOSED = "closed", "Закрыт"
        CLOSED_EARLY = "closed_early", "Закрыт досрочно"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="deposits",
        verbose_name="Пользователь",
    )
    account = models.OneToOneField(
        Account,
        on_delete=models.PROTECT,
        related_name="deposit",
        verbose_name="Счёт вклада",
        limit_choices_to={"type": Account.Type.DEPOSIT},
    )
    term_days = models.PositiveIntegerField(
        "Срок, дней",
        default=365,
        help_text="Срок хранится в днях; на форме задаётся датой закрытия вклада.",
    )
    status = models.CharField(
        "Статус", max_length=20, choices=Status.choices, default=Status.ACTIVE
    )
    closed_at = models.DateField("Дата закрытия", null=True, blank=True)
    created_at = models.DateTimeField("Создан", auto_now_add=True)

    class Meta:
        verbose_name = "Вклад"
        verbose_name_plural = "Вклады"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.bank}: {self.account.display_name}"

    @property
    def bank(self) -> Bank | None:
        """Банк вклада — банк его счёта."""
        return self.account.bank

    @property
    def current_term(self):
        return self.terms.order_by("-start_date", "-id").first()

    @property
    def term_months(self) -> int:
        """Срок в месяцах для отображения (округление до целого)."""
        return days_to_months(self.term_days)

    @property
    def balance(self) -> Decimal:
        return self.account.balance

    def clean(self) -> None:
        errors = {}
        if self.term_days is not None and self.term_days <= 0:
            errors["term_days"] = "Срок должен быть больше нуля."
        if self.account_id:
            if self.account.user_id != self.user_id:
                errors["account"] = "Счёт принадлежит другому пользователю."
            elif self.account.type != Account.Type.DEPOSIT:
                errors["account"] = "Для вклада нужен счёт типа «Вклад»."
        if errors:
            raise ValidationError(errors)


class DepositTerm(models.Model):
    """Срок вклада. Новый срок создаётся при каждой пролонгации."""

    deposit = models.ForeignKey(
        Deposit,
        on_delete=models.CASCADE,
        related_name="terms",
        verbose_name="Вклад",
    )
    start_date = models.DateField("Начало срока")
    end_date = models.DateField("Окончание срока")
    interest_rate = models.DecimalField(
        "Ставка, % годовых", max_digits=6, decimal_places=3, default=Decimal("0")
    )
    accrued_interest = models.DecimalField(
        "Начислено процентов", max_digits=12, decimal_places=2, default=Decimal("0")
    )
    start_balance = models.DecimalField(
        "Баланс на начало срока",
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text="Баланс счёта вклада на момент создания срока.",
    )
    income_edited = models.BooleanField(
        "Доход задан вручную",
        default=False,
        help_text="Если включено, авторасчёт процентов не перезаписывает доход.",
    )
    closed_early = models.BooleanField("Закрыт досрочно", default=False)

    class Meta:
        verbose_name = "Срок вклада"
        verbose_name_plural = "Сроки вкладов"
        ordering = ["start_date", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["deposit", "start_date"],
                name="unique_deposit_term_start",
            )
        ]

    def __str__(self) -> str:
        return f"{self.start_date:%d.%m.%Y} — {self.end_date:%d.%m.%Y} ({self.interest_rate}%)"

    @property
    def days(self) -> int:
        return (self.end_date - self.start_date).days

    @property
    def months(self) -> int:
        """Длительность срока в месяцах для отображения."""
        return days_to_months(self.days)

    def clean(self) -> None:
        errors = {}
        if self.start_date and self.end_date and self.end_date <= self.start_date:
            errors["end_date"] = "Дата окончания должна быть позже даты начала."
        if self.interest_rate is not None and self.interest_rate < 0:
            errors["interest_rate"] = "Ставка не может быть отрицательной."
        if errors:
            raise ValidationError(errors)
