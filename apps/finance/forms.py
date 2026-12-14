"""Формы финансов: счета, категории, операции, переводы."""
from datetime import date

from django import forms

from apps.accounts.forms import BootstrapMixin

from .models import Account, Bank, Category, Transaction, Transfer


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
        if not self.instance.pk or self.instance.type != Account.Type.DEPOSIT:
            self.fields["type"].choices = [
                choice
                for choice in Account.Type.choices
                if choice[0] != Account.Type.DEPOSIT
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
        requires_bank = account_type in {
            Account.Type.CARD,
            Account.Type.DEPOSIT,
            Account.Type.BANK_ACCOUNT,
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


class TransactionForm(BootstrapMixin, forms.ModelForm):
    """Тип операции определяется выбранной категорией."""

    class Meta:
        model = Transaction
        fields = ("account", "category", "amount", "date", "comment")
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
