"""Формы вкладов."""
from datetime import date
from decimal import Decimal

from django import forms

from apps.accounts.forms import BootstrapMixin
from apps.finance.models import Account

from .models import Deposit


class DepositCreateForm(BootstrapMixin, forms.Form):
    """Создаёт счёт типа «Вклад», карточку вклада и первый срок."""

    account_name = forms.CharField(label="Название счёта", max_length=100)
    bank = forms.CharField(label="Банк", max_length=100)
    amount = forms.DecimalField(
        label="Сумма вклада, ₽", max_digits=12, decimal_places=2, min_value=Decimal("0.01")
    )
    interest_rate = forms.DecimalField(
        label="Ставка, % годовых", max_digits=6, decimal_places=3, min_value=Decimal("0")
    )
    start_date = forms.DateField(
        label="Дата открытия",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        input_formats=["%Y-%m-%d"],
        initial=date.today,
    )
    end_date = forms.DateField(
        label="Дата закрытия вклада",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        input_formats=["%Y-%m-%d"],
        help_text="Укажите конкретную дату окончания срока. В базе срок хранится в днях.",
    )
    auto_renewal = forms.BooleanField(
        label="Автопролонгация по договору", required=False
    )
    comment = forms.CharField(
        label="Комментарий", required=False, widget=forms.Textarea(attrs={"rows": 2})
    )

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["account_name"].initial = "Вклад"
        self._apply_bootstrap()

    def clean_account_name(self):
        name = self.cleaned_data["account_name"].strip()
        if Account.objects.filter(user=self.user, name__iexact=name).exists():
            raise forms.ValidationError("Счёт с таким названием уже существует.")
        return name

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("start_date")
        end = cleaned.get("end_date")
        if start and end and end <= start:
            self.add_error(
                "end_date",
                "Дата закрытия должна быть позже даты открытия.",
            )
        return cleaned

    def save(self) -> Deposit:
        data = self.cleaned_data
        start_date = data["start_date"]
        end_date = data["end_date"]
        term_days = (end_date - start_date).days
        account = Account.objects.create(
            user=self.user,
            name=data["account_name"],
            type=Account.Type.DEPOSIT,
            initial_balance=data["amount"],
        )
        deposit = Deposit.objects.create(
            user=self.user,
            account=account,
            bank=data["bank"],
            term_days=term_days,
            auto_renewal=data["auto_renewal"],
            comment=data["comment"],
        )
        deposit.terms.create(
            start_date=start_date,
            end_date=end_date,
            interest_rate=data["interest_rate"],
        )
        return deposit


class DepositProlongForm(BootstrapMixin, forms.Form):
    new_rate = forms.DecimalField(
        label="Ставка на новый срок, % годовых",
        max_digits=6,
        decimal_places=3,
        min_value=Decimal("0"),
    )

    def __init__(self, *args, deposit: Deposit, **kwargs):
        super().__init__(*args, **kwargs)
        self.deposit = deposit
        term = deposit.current_term
        if term and not self.is_bound:
            self.fields["new_rate"].initial = term.interest_rate
        self._apply_bootstrap()


class DepositCloseForm(BootstrapMixin, forms.Form):
    target_account = forms.ModelChoiceField(
        label="Куда вернуть деньги",
        queryset=Account.objects.none(),
        required=False,
        help_text="Счёт, на который вернётся тело вклада.",
    )

    def __init__(self, *args, deposit: Deposit, **kwargs):
        super().__init__(*args, **kwargs)
        self.deposit = deposit
        self.fields["target_account"].queryset = (
            Account.objects.filter(user=deposit.user, is_active=True)
            .exclude(pk=deposit.account_id)
            .order_by("name")
        )
        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        target = cleaned.get("target_account")
        if self.deposit.account.balance > 0 and target is None:
            self.add_error(
                "target_account",
                "Выберите счёт, на который вернуть тело вклада.",
            )
        return cleaned
