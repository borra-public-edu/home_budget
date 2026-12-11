"""Модели бюджетов."""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models

from apps.finance.models import Category


class Budget(models.Model):
    """Лимит расходов по категории на месяц."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="budgets",
        verbose_name="Пользователь",
    )
    category = models.ForeignKey(
        Category,
        on_delete=models.PROTECT,
        related_name="budgets",
        verbose_name="Категория",
        limit_choices_to={"kind": Category.Kind.EXPENSE},
    )
    period = models.DateField("Месяц", help_text="Первое число месяца")
    limit_amount = models.DecimalField(
        "Лимит", max_digits=12, decimal_places=2, default=Decimal("0.00")
    )

    class Meta:
        verbose_name = "Бюджет"
        verbose_name_plural = "Бюджеты"
        ordering = ["-period", "category__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "category", "period"],
                name="unique_budget_per_month",
            )
        ]

    def __str__(self) -> str:
        return f"{self.category.name}: {self.limit_amount} на {self.period:%m.%Y}"

    def clean(self) -> None:
        errors = {}
        if self.limit_amount is not None and self.limit_amount <= 0:
            errors["limit_amount"] = "Лимит должен быть больше нуля."
        if self.category_id:
            if self.category.user_id != self.user_id:
                errors["category"] = "Категория принадлежит другому пользователю."
            elif self.category.kind != Category.Kind.EXPENSE:
                errors["category"] = "Бюджет задаётся только для расходной категории."
        if self.period and self.period.day != 1:
            errors["period"] = "Период должен быть первым числом месяца."
        if errors:
            raise ValidationError(errors)
