from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.budgets.models import Budget
from apps.deposits.models import Deposit
from apps.finance.models import Account, Bank, Category, Transaction


class AuthTests(TestCase):
    def test_register_logs_user_in(self):
        response = self.client.post(
            reverse("accounts:register"),
            {
                "username": "newbie",
                "email": "newbie@example.com",
                "password1": "strong-pass-12345",
                "password2": "strong-pass-12345",
            },
        )
        self.assertRedirects(response, reverse("dashboard"))
        self.assertTrue(User.objects.filter(username="newbie").exists())

    def test_login_page_renders(self):
        self.assertEqual(
            self.client.get(reverse("accounts:login")).status_code, 200
        )


class DataSmokeTests(TestCase):
    """Страницы с заполненными данными (включая графики и вклады)."""

    def setUp(self):
        self.user = User.objects.create_user("datauser", password="pass12345")
        self.client.force_login(self.user)
        self.account = Account.objects.create(
            user=self.user, name="Карта", initial_balance=Decimal("10000.00")
        )
        self.salary = Category.objects.create(
            user=self.user, name="Зарплата", kind=Category.Kind.INCOME
        )
        self.food = Category.objects.create(
            user=self.user, name="Продукты", kind=Category.Kind.EXPENSE
        )
        self.transaction = Transaction.objects.create(
            user=self.user,
            account=self.account,
            category=self.food,
            kind=Category.Kind.EXPENSE,
            amount=Decimal("1500.00"),
            date=date(2026, 3, 10),
            comment="Покупка",
        )
        self.bank = Bank.objects.create(user=self.user, name="Тест-банк")
        self.deposit_account = Account.objects.create(
            user=self.user,
            name="Вклад",
            type=Account.Type.DEPOSIT,
            bank=self.bank,
            number="1234",
            initial_balance=Decimal("50000.00"),
        )
        self.deposit = Deposit.objects.create(
            user=self.user,
            account=self.deposit_account,
            term_days=365,
        )
        self.deposit.terms.create(
            start_date=date(2025, 1, 1),
            end_date=date(2026, 1, 1),
            interest_rate=Decimal("12.5"),
        )
        self.budget = Budget.objects.create(
            user=self.user,
            category=self.food,
            period=date(2026, 3, 1),
            limit_amount=Decimal("5000.00"),
        )

    def test_data_pages(self):
        urls = [
            reverse("dashboard"),
            reverse("finance_accounts:list"),
            reverse("finance_accounts:update", args=[self.account.pk]),
            reverse("finance_accounts:history", args=[self.account.pk]),
            reverse("finance_banks:list"),
            reverse("finance_categories:list"),
            reverse("finance_operations:list"),
            reverse("finance_operations:update", args=[self.transaction.pk]),
            reverse("finance_operations:transfers"),
            reverse("deposits:list"),
            reverse("deposits:detail", args=[self.deposit.pk]),
            reverse("deposits:prolong", args=[self.deposit.pk]),
            reverse("deposits:close", args=[self.deposit.pk]),
            reverse("deposits:close_early", args=[self.deposit.pk]),
            reverse("deposits:analytics"),
            reverse("budgets:list"),
            reverse("budgets:update", args=[self.budget.pk]),
            reverse("reports:report") + "?date_from=2026-03-01&date_to=2026-03-31",
        ]
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)


class SmokeTests(TestCase):
    """Все основные страницы открываются без ошибок на пустых данных."""

    def setUp(self):
        self.user = User.objects.create_user("smoke", password="pass12345")
        self.client.force_login(self.user)

    def test_pages(self):
        urls = [
            reverse("dashboard"),
            reverse("finance_accounts:list"),
            reverse("finance_accounts:create"),
            reverse("finance_banks:list"),
            reverse("finance_banks:create"),
            reverse("finance_categories:list"),
            reverse("finance_categories:create"),
            reverse("finance_operations:list"),
            reverse("finance_operations:create"),
            reverse("finance_operations:transfers"),
            reverse("finance_operations:transfer_create"),
            reverse("deposits:list"),
            reverse("deposits:create"),
            reverse("deposits:analytics"),
            reverse("budgets:list"),
            reverse("budgets:create"),
            reverse("reports:report"),
        ]
        for url in urls:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, url)
