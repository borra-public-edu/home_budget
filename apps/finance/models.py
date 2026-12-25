"""Модели домена финансов: счета, категории, операции, переводы."""
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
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
        BANK_ACCOUNT = "bank_account", "Банковский счёт"
        SAVINGS = "savings", "Накопительный счёт"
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
    bank = models.ForeignKey(
        Bank,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="accounts",
        verbose_name="Банк",
        help_text="Для типов «Карта», «Вклад», «Банковский счёт» и «Накопительный счёт».",
    )
    number = models.CharField(
        "Номер / последние 4 цифры",
        max_length=4,
        blank=True,
        default="",
        validators=[RegexValidator(r"^\d{4}$", "Введите ровно 4 цифры.")],
        help_text="4 цифры. Для типов «Карта», «Вклад», «Банковский счёт» и «Накопительный счёт».",
    )
    opened_at = models.DateField(
        "Дата открытия",
        default=date.today,
        help_text="Дата, когда счёт был открыт.",
    )
    comment = models.CharField(
        "Комментарий",
        max_length=128,
        blank=True,
        default="",
        help_text="До 128 символов.",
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

    @property
    def display_name(self) -> str:
        """Название счёта с последними 4 цифрами номера, если они заданы."""
        if self.number:
            return f"{self.name} ({self.number})"
        return self.name

    def __str__(self) -> str:
        return self.display_name

    def clean(self) -> None:
        errors = {}
        requires_bank = self.type in {
            self.Type.CARD,
            self.Type.DEPOSIT,
            self.Type.BANK_ACCOUNT,
            self.Type.SAVINGS,
        }
        if requires_bank and not self.bank_id:
            errors["bank"] = "Выберите банк для этого типа счёта."
        if requires_bank and not self.number:
            errors["number"] = "Укажите последние 4 цифры номера."
        if self.number and (len(self.number) != 4 or not self.number.isdigit()):
            errors["number"] = "Номер должен состоять ровно из 4 цифр."
        if errors:
            raise ValidationError(errors)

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


class Subcategory(models.Model):
    """Подкатегория внутри родительской категории."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="subcategories",
        verbose_name="Пользователь",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="subcategories",
        verbose_name="Родительская категория",
    )
    name = models.CharField("Название", max_length=100)

    class Meta:
        verbose_name = "Подкатегория"
        verbose_name_plural = "Подкатегории"
        ordering = ["category__kind", "category__name", "name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["category", "name"],
                name="unique_subcategory_per_category",
            )
        ]

    def __str__(self) -> str:
        return f"{self.category.name} — {self.name}"

    def clean(self) -> None:
        errors = {}
        if self.category_id and self.category.user_id != self.user_id:
            errors["category"] = "Категория принадлежит другому пользователю."
        if errors:
            raise ValidationError(errors)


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
    subcategory = models.ForeignKey(
        Subcategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="transactions",
        verbose_name="Подкатегория",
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
        if self.subcategory_id:
            if self.subcategory.user_id != self.user_id:
                errors["subcategory"] = "Подкатегория принадлежит другому пользователю."
            elif self.category_id and self.subcategory.category_id != self.category_id:
                errors["subcategory"] = "Подкатегория не относится к выбранной категории."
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


class SavingsAccount(models.Model):
    """Параметры накопительного счёта: тип начисления и расчётный день."""

    class PayoutDay(models.TextChoices):
        OPENING = "opening", "В дату открытия счёта"
        MONTH_END = "month_end", "Последний день месяца"

    class InterestMethod(models.TextChoices):
        DAILY = "daily", "На ежедневный остаток"
        MIN_MONTHLY = "min_monthly", "На минимальный остаток за месяц"

    account = models.OneToOneField(
        Account,
        on_delete=models.PROTECT,
        related_name="savings",
        verbose_name="Счёт",
    )
    payout_day = models.CharField(
        "Расчётный день",
        max_length=20,
        choices=PayoutDay.choices,
        default=PayoutDay.OPENING,
    )
    interest_method = models.CharField(
        "Тип начисления процентов",
        max_length=20,
        choices=InterestMethod.choices,
        default=InterestMethod.DAILY,
    )
    created_at = models.DateTimeField("Создан", auto_now_add=True)

    class Meta:
        verbose_name = "Накопительный счёт"
        verbose_name_plural = "Накопительные счета"

    def __str__(self) -> str:
        return f"Накопительный счёт: {self.account.display_name}"


class SavingsRate(models.Model):
    """История процентных ставок накопительного счёта."""

    savings_account = models.ForeignKey(
        SavingsAccount,
        on_delete=models.CASCADE,
        related_name="rates",
        verbose_name="Накопительный счёт",
    )
    rate = models.DecimalField(
        "Ставка, % годовых",
        max_digits=6,
        decimal_places=3,
        default=Decimal("0"),
    )
    effective_date = models.DateField("Действует с")
    created_at = models.DateTimeField("Создана", auto_now_add=True)

    class Meta:
        verbose_name = "Ставка накопительного счёта"
        verbose_name_plural = "Ставки накопительных счетов"
        ordering = ["-effective_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["savings_account", "effective_date"],
                name="unique_savings_rate_date",
            )
        ]

    def __str__(self) -> str:
        return f"{self.rate}% с {self.effective_date:%d.%m.%Y}"


class SavingsPayout(models.Model):
    """История выплат процентов по накопительному счёту."""

    savings_account = models.ForeignKey(
        SavingsAccount,
        on_delete=models.CASCADE,
        related_name="payouts",
        verbose_name="Накопительный счёт",
    )
    period_start = models.DateField("Начало периода")
    period_end = models.DateField("Дата выплаты")
    calculated_amount = models.DecimalField(
        "Расчётная сумма",
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    amount = models.DecimalField(
        "Начислено", max_digits=12, decimal_places=2, default=Decimal("0.00")
    )
    transaction = models.OneToOneField(
        Transaction,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="savings_payout",
        verbose_name="Операция дохода",
    )
    created_at = models.DateTimeField("Создана", auto_now_add=True)

    class Meta:
        verbose_name = "Выплата процентов"
        verbose_name_plural = "Выплаты процентов"
        ordering = ["-period_end", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["savings_account", "period_end"],
                name="unique_savings_payout_period",
            )
        ]

    def __str__(self) -> str:
        return f"{self.period_start:%d.%m.%Y} — {self.period_end:%d.%m.%Y}: {self.amount}"
