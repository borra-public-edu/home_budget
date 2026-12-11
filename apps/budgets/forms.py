"""Формы бюджетов."""
from datetime import date
from decimal import Decimal

from django import forms

from apps.accounts.forms import BootstrapMixin
from apps.finance.models import Category

from .models import Budget


class MonthInput(forms.DateInput):
    input_type = "month"

    def format_value(self, value):
        if isinstance(value, date):
            return value.strftime("%Y-%m")
        return value


class BudgetForm(BootstrapMixin, forms.ModelForm):
    period = forms.DateField(
        label="Месяц",
        widget=MonthInput(format="%Y-%m"),
        input_formats=["%Y-%m"],
    )

    class Meta:
        model = Budget
        fields = ("category", "period", "limit_amount")

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if not self.instance.pk:
            self.instance.user = user
        self.fields["category"].queryset = Category.objects.filter(
            user=user, kind=Category.Kind.EXPENSE, is_archived=False
        )
        self.fields["limit_amount"].min_value = Decimal("0.01")
        if not self.is_bound and not self.instance.pk:
            today = date.today()
            self.fields["period"].initial = date(today.year, today.month, 1)
        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        period = cleaned.get("period")
        category = cleaned.get("category")
        if period:
            cleaned["period"] = date(period.year, period.month, 1)
        if period and category:
            qs = Budget.objects.filter(
                user=self.user, category=category, period=cleaned["period"]
            )
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                self.add_error("period", "Бюджет на эту категорию и месяц уже задан.")
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.user = self.user
        if commit:
            instance.full_clean()
            instance.save()
        return instance
