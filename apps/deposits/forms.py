"""Формы вкладов."""
from datetime import date, timedelta
from decimal import Decimal

from django import forms

from apps.accounts.forms import BootstrapMixin
from apps.finance.models import Account, Bank

from .models import Deposit
from .services import default_early_income, interest_amount


class DepositCreateForm(BootstrapMixin, forms.Form):
    """Создаёт счёт типа «Вклад», карточку вклада и первый срок."""

    account_name = forms.CharField(label="Название счёта", max_length=100)
    bank = forms.ModelChoiceField(
        label="Банк",
        queryset=Bank.objects.none(),
        help_text="Банк выбирается из справочника банков.",
    )
    account_number = forms.CharField(
        label="Номер / последние 4 цифры",
        max_length=4,
        help_text="4 цифры номера счёта или карты.",
    )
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
    account_comment = forms.CharField(
        label="Комментарий",
        max_length=128,
        required=False,
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text="До 128 символов.",
    )

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["account_name"].initial = "Вклад"
        self.fields["bank"].queryset = Bank.objects.filter(user=user)
        self._apply_bootstrap()

    def clean_account_number(self):
        number = self.cleaned_data["account_number"].strip()
        if len(number) != 4 or not number.isdigit():
            raise forms.ValidationError("Номер должен состоять ровно из 4 цифр.")
        return number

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
        account = Account(
            user=self.user,
            name=data["account_name"],
            type=Account.Type.DEPOSIT,
            bank=data["bank"],
            number=data["account_number"],
            opened_at=start_date,
            comment=data["account_comment"],
            initial_balance=data["amount"],
        )
        account.full_clean()
        account.save()
        deposit = Deposit.objects.create(
            user=self.user,
            account=account,
            term_days=term_days,
        )
        deposit.terms.create(
            start_date=start_date,
            end_date=end_date,
            interest_rate=data["interest_rate"],
            start_balance=data["amount"],
        )
        return deposit


class DepositProlongForm(BootstrapMixin, forms.Form):
    new_rate = forms.DecimalField(
        label="Ставка на новый срок, % годовых",
        max_digits=6,
        decimal_places=3,
        min_value=Decimal("0"),
    )
    new_end_date = forms.DateField(
        label="Новая дата закрытия",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        input_formats=["%Y-%m-%d"],
        help_text=(
            "Дата окончания нового срока. По умолчанию — та же длительность, "
            "что у текущего срока."
        ),
    )

    def __init__(self, *args, deposit: Deposit, **kwargs):
        super().__init__(*args, **kwargs)
        self.deposit = deposit
        term = deposit.current_term
        if term and not self.is_bound:
            self.fields["new_rate"].initial = term.interest_rate
            self.fields["new_end_date"].initial = term.end_date + timedelta(
                days=term.days
            )
        self._apply_bootstrap()

    def clean_new_end_date(self):
        end_date = self.cleaned_data.get("new_end_date")
        term = self.deposit.current_term
        if end_date and term and end_date <= term.end_date:
            raise forms.ValidationError(
                "Новая дата закрытия должна быть позже окончания текущего срока."
            )
        return end_date


class MoneyInputField(forms.DecimalField):
    """Денежное поле: принимает запятую и пробелы как разделители."""

    def to_python(self, value):
        if isinstance(value, str):
            value = (
                value.replace("\u00a0", "")
                .replace(" ", "")
                .replace(",", ".")
            )
        return super().to_python(value)


class DepositIncomeForm(BootstrapMixin, forms.Form):
    """Ручная правка фактического дохода (начисленных процентов) по вкладу."""

    accrued_interest = MoneyInputField(
        label="Доход по вкладу, ₽",
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0"),
        help_text=(
            "Фактическая сумма процентов за текущий срок. При сохранении доход "
            "зачисляется на счёт вклада."
        ),
    )

    def __init__(self, *args, deposit: Deposit, **kwargs):
        super().__init__(*args, **kwargs)
        self.deposit = deposit
        term = deposit.current_term
        if term and not self.is_bound:
            calculated = interest_amount(
                deposit.balance, term.interest_rate, term.days
            )
            self.fields["accrued_interest"].initial = (
                term.accrued_interest or calculated
            )
        self._apply_bootstrap()


class DepositCloseForm(BootstrapMixin, forms.Form):
    target_account = forms.ModelChoiceField(
        label="Куда вернуть деньги",
        queryset=Account.objects.none(),
        required=False,
        help_text="Счёт, на который вернутся деньги со вклада.",
    )
    income = MoneyInputField(
        label="Доход при досрочном закрытии, ₽",
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0"),
        help_text=(
            "По умолчанию — 0,01% годовых от суммы вклада за фактическое число "
            "прошедших дней. Можно ввести свою сумму или 0, если проценты "
            "не начисляются."
        ),
    )

    def __init__(self, *args, deposit: Deposit, early: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self.deposit = deposit
        self.early = early
        if not early:
            self.fields.pop("income")
        elif not self.is_bound:
            term = deposit.current_term
            days = (date.today() - term.start_date).days if term else 0
            self.fields["income"].initial = default_early_income(
                deposit.account.balance, days
            )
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
