"""Модели домена финансов: счета, категории, операции, переводы."""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q, Sum


class Bank(models.Model):
    """Справочник банков пользователя."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="banks",
        verbose_name="Пользователь",
    )
    name = models.CharField("Название", max_length=100)

    class Meta:
        verbose_name = "Банк"
        verbose_name_plural = "Банки"
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "name"], name="unique_bank_name_per_user"
            )
        ]

    def __str__(self) -> str:
        return self.name


class Account(models.Model):
    """Счёт пользователя: наличные, карта, вклад или другое."""

    class Type(models.TextChoices):
        CASH = "cash", "Наличные"
        CARD = "card", "Карта"
        DEPOSIT = "deposit", "Вклад"
        OTHER = "other", "Другое"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="accounts",
        verbose_name="Пользователь",
    )
    name = models.CharField("Название", max_length=100)
    type = models.CharField(
        "Тип", max_length=20, choices=Type.choices, default=Type.CASH
    )
    initial_balance = models.DecimalField(
        "Начальный баланс", max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    is_active = models.BooleanField("Активен", default=True)
    created_at = models.DateTimeField("Создан", auto_now_add=True)

    class Meta:
        verbose_name = "Счёт"
        verbose_name_plural = "Счета"
        ordering = ["name", "id"]

    def __str__(self) -> str:
        return self.name

    @property
    def balance(self) -> Decimal:
        """Текущий баланс: начальный остаток + доходы − расходы + переводы."""
        totals = self.transactions.aggregate(
            income=Sum("amount", filter=Q(kind=Transaction.Kind.INCOME)),
            expense=Sum("amount", filter=Q(kind=Transaction.Kind.EXPENSE)),
        )
        incoming = self.incoming_transfers.aggregate(total=Sum("amount"))["total"]
        outgoing = self.outgoing_transfers.aggregate(total=Sum("amount"))["total"]
        return (
            (self.initial_balance or Decimal("0"))
            + (totals["income"] or Decimal("0"))
            - (totals["expense"] or Decimal("0"))
            + (incoming or Decimal("0"))
            - (outgoing or Decimal("0"))
        ).quantize(Decimal("0.01"))


class Category(models.Model):
    """Категория доходов или расходов."""

    class Kind(models.TextChoices):
        INCOME = "income", "Доход"
        EXPENSE = "expense", "Расход"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="categories",
        verbose_name="Пользователь",
    )
    name = models.CharField("Название", max_length=100)
    kind = models.CharField("Тип", max_length=10, choices=Kind.choices)
    is_archived = models.BooleanField("В архиве", default=False)

    class Meta:
        verbose_name = "Категория"
        verbose_name_plural = "Категории"
        ordering = ["kind", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "name", "kind"],
                name="unique_category_per_user_and_kind",
            )
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.get_kind_display().lower()})"


class Transaction(models.Model):
    """Доход или расход по счёту."""

    class Kind(models.TextChoices):
        INCOME = "income", "Доход"
        EXPENSE = "expense", "Расход"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="transactions",
        verbose_name="Пользователь",
    )
    account = models.ForeignKey(
        Account,
        on_delete=models.PROTECT,
        related_name="transactions",
        verbose_name="Счёт",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="transactions",
        verbose_name="Категория",
    )
    kind = models.CharField("Тип", max_length=10, choices=Kind.choices)
    amount = models.DecimalField("Сумма", max_digits=12, decimal_places=2)
    date = models.DateField("Дата")
    comment = models.CharField("Комментарий", max_length=255, blank=True)
    created_at = models.DateTimeField("Создана", auto_now_add=True)

    class Meta:
        verbose_name = "Операция"
        verbose_name_plural = "Операции"
        ordering = ["-date", "-id"]
        indexes = [models.Index(fields=["user", "date"])]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} {self.amount} — {self.category}"

    def clean(self) -> None:
        errors = {}
        if self.amount is not None and self.amount <= 0:
            errors["amount"] = "Сумма должна быть больше нуля."
        if self.account_id and self.account.user_id != self.user_id:
            errors["account"] = "Счёт принадлежит другому пользователю."
        if self.category_id:
            if self.category.user_id != self.user_id:
                errors["category"] = "Категория принадлежит другому пользователю."
            elif self.kind and self.category.kind != self.kind:
                errors["category"] = "Тип категории не совпадает с типом операции."
        if errors:
            raise ValidationError(errors)


class Transfer(models.Model):
    """Перевод денег между счетами пользователя."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="transfers",
        verbose_name="Пользователь",
    )
    from_account = models.ForeignKey(
        Account,
        on_delete=models.PROTECT,
        related_name="outgoing_transfers",
        verbose_name="Со счёта",
    )
    to_account = models.ForeignKey(
        Account,
        on_delete=models.PROTECT,
        related_name="incoming_transfers",
        verbose_name="На счёт",
    )
    amount = models.DecimalField("Сумма", max_digits=12, decimal_places=2)
    date = models.DateField("Дата")
    comment = models.CharField("Комментарий", max_length=255, blank=True)
    created_at = models.DateTimeField("Создан", auto_now_add=True)

    class Meta:
        verbose_name = "Перевод"
        verbose_name_plural = "Переводы"
        ordering = ["-date", "-id"]

    def __str__(self) -> str:
        return f"{self.from_account} → {self.to_account}: {self.amount}"

    def clean(self) -> None:
        errors = {}
        if self.amount is not None and self.amount <= 0:
            errors["amount"] = "Сумма должна быть больше нуля."
        if self.from_account_id and self.to_account_id:
            if self.from_account_id == self.to_account_id:
                errors["to_account"] = "Счета перевода должны различаться."
            for field in ("from_account", "to_account"):
                account = getattr(self, field)
                if account.user_id != self.user_id:
                    errors[field] = "Счёт принадлежит другому пользователю."
        if errors:
            raise ValidationError(errors)
