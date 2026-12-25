"""Формы финансов: счета, категории, операции, переводы."""
from datetime import date
from decimal import Decimal

from django import forms

from apps.accounts.forms import BootstrapMixin

from .models import (
    Account,
    Bank,
    Category,
    SavingsAccount,
    Subcategory,
    Transaction,
    Transfer,
)


class AccountForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Account
        fields = (
            "name",
            "type",
            "bank",
            "number",
            "opened_at",
            "initial_balance",
            "is_active",
            "comment",
        )
        widgets = {
            "opened_at": forms.DateInput(
                attrs={"type": "date"}, format="%Y-%m-%d"
            ),
        }

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["bank"].queryset = Bank.objects.filter(user=user)
        self.fields["opened_at"].input_formats = ["%Y-%m-%d"]
        if not self.instance.pk or self.instance.type not in {
            Account.Type.DEPOSIT,
            Account.Type.SAVINGS,
        }:
            self.fields["type"].choices = [
                choice
                for choice in Account.Type.choices
                if choice[0]
                not in {Account.Type.DEPOSIT, Account.Type.SAVINGS}
            ]
        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        account_type = cleaned.get("type")
        bank = cleaned.get("bank")
        number = cleaned.get("number")
        if account_type == Account.Type.DEPOSIT and not (
            self.instance.pk and self.instance.type == Account.Type.DEPOSIT
        ):
            self.add_error(
                "type",
                "Вклад создаётся только через форму создания вклада.",
            )
        if account_type == Account.Type.SAVINGS and not (
            self.instance.pk and self.instance.type == Account.Type.SAVINGS
        ):
            self.add_error(
                "type",
                "Накопительный счёт создаётся только через отдельную форму.",
            )
        requires_bank = account_type in {
            Account.Type.CARD,
            Account.Type.DEPOSIT,
            Account.Type.BANK_ACCOUNT,
            Account.Type.SAVINGS,
        }
        if requires_bank and not bank:
            self.add_error("bank", "Выберите банк для этого типа счёта.")
        if requires_bank and not number:
            self.add_error("number", "Укажите последние 4 цифры номера.")
        if number and (len(number) != 4 or not number.isdigit()):
            self.add_error("number", "Номер должен состоять ровно из 4 цифр.")
        if not requires_bank:
            cleaned["bank"] = None
            cleaned["number"] = ""
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.user = self.user
        if commit:
            instance.full_clean()
            instance.save()
        return instance


class BankForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Bank
        fields = ("name",)

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self._apply_bootstrap()

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        qs = Bank.objects.filter(user=self.user, name__iexact=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError("Банк с таким названием уже существует.")
        return name

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.user = self.user
        if commit:
            instance.full_clean()
            instance.save()
        return instance


class CategoryForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Category
        fields = ("name", "kind")

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        name = (cleaned.get("name") or "").strip()
        kind = cleaned.get("kind")
        if name and kind:
            qs = Category.objects.filter(user=self.user, name__iexact=name, kind=kind)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise forms.ValidationError("Такая категория уже существует.")
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.user = self.user
        if commit:
            instance.full_clean()
            instance.save()
        return instance


class SubcategoryForm(BootstrapMixin, forms.ModelForm):
    """Создаёт и редактирует подкатегорию внутри категории пользователя."""

    class Meta:
        model = Subcategory
        fields = ("category", "name")

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if not self.instance.pk:
            self.instance.user = user
        categories = Category.objects.filter(user=user)
        if not self.instance.pk:
            categories = categories.filter(is_archived=False)
        self.fields["category"].queryset = categories
        self.fields["category"].label = "Родительская категория"
        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        name = (cleaned.get("name") or "").strip()
        category = cleaned.get("category")
        if category and category.user_id != self.user.id:
            self.add_error("category", "Категория принадлежит другому пользователю.")
        if name and category:
            qs = Subcategory.objects.filter(category=category)
            if self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if any(item.name.strip().lower() == name.lower() for item in qs):
                self.add_error(
                    "name", "Такая подкатегория уже есть у этой категории."
                )
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.user = self.user
        if commit:
            instance.full_clean()
            instance.save()
        return instance


class TransactionForm(BootstrapMixin, forms.ModelForm):
    """Тип операции определяется выбранной категорией."""

    class Meta:
        model = Transaction
        fields = ("account", "category", "subcategory", "amount", "date", "comment")
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if not self.instance.pk:
            self.instance.user = user
        accounts = Account.objects.filter(user=user)
        if not self.instance.pk:
            accounts = accounts.filter(is_active=True)
        self.fields["account"].queryset = accounts
        categories = Category.objects.filter(user=user)
        if not self.instance.pk:
            categories = categories.filter(is_archived=False)
        self.fields["category"].queryset = categories
        self.fields["category"].label = "Категория (доход или расход)"
        subcategories = Subcategory.objects.filter(user=user).select_related(
            "category"
        )
        if not self.instance.pk:
            subcategories = subcategories.filter(category__is_archived=False)
        all_subcategories = list(subcategories.order_by("name", "id"))
        self.subcategory_options = {}
        for subcategory in all_subcategories:
            self.subcategory_options.setdefault(
                str(subcategory.category_id), []
            ).append({"id": subcategory.pk, "name": subcategory.name})

        if self.is_bound:
            selected_category = self.data.get("category")
        elif self.instance.pk:
            selected_category = self.instance.category_id
        else:
            selected_category = None
        try:
            selected_category = (
                int(selected_category) if selected_category else None
            )
        except (TypeError, ValueError):
            selected_category = None
        if selected_category:
            self.fields["subcategory"].queryset = subcategories.filter(
                category_id=selected_category
            )
        else:
            self.fields["subcategory"].queryset = Subcategory.objects.none()
        self.fields["subcategory"].required = False
        self.fields["subcategory"].label = "Подкатегория (необязательно)"
        if not self.is_bound and not self.instance.pk:
            self.fields["date"].initial = date.today()
        self.fields["date"].input_formats = ["%Y-%m-%d"]
        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        category = cleaned.get("category")
        account = cleaned.get("account")
        if account and account.user_id != self.user.id:
            self.add_error("account", "Счёт принадлежит другому пользователю.")
        if category and category.user_id != self.user.id:
            self.add_error("category", "Категория принадлежит другому пользователю.")
        subcategory = cleaned.get("subcategory")
        if subcategory:
            if subcategory.user_id != self.user.id:
                self.add_error(
                    "subcategory", "Подкатегория принадлежит другому пользователю."
                )
            elif category and subcategory.category_id != category.pk:
                self.add_error(
                    "subcategory", "Подкатегория не относится к выбранной категории."
                )
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.user = self.user
        instance.kind = self.cleaned_data["category"].kind
        if commit:
            instance.full_clean()
            instance.save()
        return instance


class TransferForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Transfer
        fields = ("from_account", "to_account", "amount", "date", "comment")
        widgets = {
            "date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if not self.instance.pk:
            self.instance.user = user
        accounts = Account.objects.filter(user=user)
        if not self.instance.pk:
            accounts = accounts.filter(is_active=True)
        self.fields["from_account"].queryset = accounts
        self.fields["to_account"].queryset = accounts
        if not self.is_bound and not self.instance.pk:
            self.fields["date"].initial = date.today()
        self.fields["date"].input_formats = ["%Y-%m-%d"]
        self._apply_bootstrap()

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("from_account") and cleaned.get("to_account"):
            if cleaned["from_account"] == cleaned["to_account"]:
                self.add_error("to_account", "Счета перевода должны различаться.")
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        instance.user = self.user
        if commit:
            instance.full_clean()
            instance.save()
        return instance


class SavingsAccountForm(BootstrapMixin, forms.Form):
    """Создаёт счёт типа «Накопительный счёт» с начальной ставкой."""

    opened_at = forms.DateField(
        label="Дата открытия счёта",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        input_formats=["%Y-%m-%d"],
        initial=date.today,
    )
    name = forms.CharField(label="Название счёта", max_length=100)
    bank = forms.ModelChoiceField(
        label="Банк",
        queryset=Bank.objects.none(),
    )
    number = forms.CharField(
        label="Номер / последние 4 цифры",
        max_length=4,
        help_text="4 цифры номера счёта или карты.",
    )
    initial_balance = forms.DecimalField(
        label="Начальный баланс, ₽",
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0"),
    )
    rate = forms.DecimalField(
        label="Начальная ставка, % годовых",
        max_digits=6,
        decimal_places=3,
        min_value=Decimal("0"),
    )
    interest_method = forms.ChoiceField(
        label="Тип начисления процентов",
        choices=SavingsAccount.InterestMethod.choices,
    )
    payout_day = forms.ChoiceField(
        label="Расчётный день",
        choices=SavingsAccount.PayoutDay.choices,
    )
    comment = forms.CharField(
        label="Комментарий",
        max_length=128,
        required=False,
        help_text="До 128 символов.",
    )

    def __init__(self, user, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        self.fields["bank"].queryset = Bank.objects.filter(user=user)
        self._apply_bootstrap()

    def clean_number(self):
        number = self.cleaned_data["number"].strip()
        if len(number) != 4 or not number.isdigit():
            raise forms.ValidationError("Номер должен состоять ровно из 4 цифр.")
        return number

    def save(self) -> Account:
        data = self.cleaned_data
        account = Account(
            user=self.user,
            name=data["name"],
            type=Account.Type.SAVINGS,
            bank=data["bank"],
            number=data["number"],
            opened_at=data["opened_at"],
            initial_balance=data["initial_balance"],
            comment=data["comment"],
        )
        account.full_clean()
        account.save()
        savings = SavingsAccount.objects.create(
            account=account,
            payout_day=data["payout_day"],
            interest_method=data["interest_method"],
        )
        savings.rates.create(
            rate=data["rate"],
            effective_date=data["opened_at"],
        )
        return account


class SavingsRateForm(BootstrapMixin, forms.Form):
    rate = forms.DecimalField(
        label="Новая ставка, % годовых",
        max_digits=6,
        decimal_places=3,
        min_value=Decimal("0"),
    )
    effective_date = forms.DateField(
        label="Действует с",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        input_formats=["%Y-%m-%d"],
        initial=date.today,
    )

    def __init__(self, *args, savings, **kwargs):
        super().__init__(*args, **kwargs)
        self.savings = savings
        self.fields["effective_date"].widget.attrs["min"] = (
            savings.account.opened_at.isoformat()
        )
        if not self.is_bound:
            latest = savings.rates.order_by("-effective_date").first()
            if latest:
                self.fields["rate"].initial = latest.rate
        self._apply_bootstrap()

    def clean_effective_date(self):
        value = self.cleaned_data["effective_date"]
        if value < self.savings.account.opened_at:
            raise forms.ValidationError(
                "Дата начала действия ставки не может быть раньше открытия счёта."
            )
        return value


class SavingsPayoutForm(BootstrapMixin, forms.Form):
    amount = forms.DecimalField(
        label="Сумма дохода, ₽",
        max_digits=12,
        decimal_places=2,
        min_value=Decimal("0"),
    )

    def __init__(self, *args, calculated, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.is_bound:
            self.fields["amount"].initial = calculated
        self._apply_bootstrap()
