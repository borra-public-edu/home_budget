from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.finance.models import Account, Category, Transaction, Transfer

from .services import report_data


class ReportServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("frank", password="pass12345")
        self.account = Account.objects.create(user=self.user, name="Карта")
        self.salary = Category.objects.create(
            user=self.user, name="Зарплата", kind=Category.Kind.INCOME
        )
        self.food = Category.objects.create(
            user=self.user, name="Продукты", kind=Category.Kind.EXPENSE
        )

    def test_report_totals_and_categories(self):
        Transaction.objects.create(
            user=self.user,
            account=self.account,
            category=self.salary,
            kind=Category.Kind.INCOME,
            amount=Decimal("50000.00"),
            date=date(2026, 1, 10),
        )
        Transaction.objects.create(
            user=self.user,
            account=self.account,
            category=self.food,
            kind=Category.Kind.EXPENSE,
            amount=Decimal("3000.00"),
            date=date(2026, 1, 12),
        )
        data = report_data(self.user, date(2026, 1, 1), date(2026, 1, 31))
        self.assertEqual(data["income"], Decimal("50000.00"))
        self.assertEqual(data["expense"], Decimal("3000.00"))
        self.assertEqual(data["balance"], Decimal("47000.00"))
        self.assertEqual(len(data["monthly"]), 1)

    def test_transfers_are_not_income_or_expense(self):
        other = Account.objects.create(user=self.user, name="Наличные")
        Transfer.objects.create(
            user=self.user,
            from_account=self.account,
            to_account=other,
            amount=Decimal("5000.00"),
            date=date(2026, 2, 1),
        )
        data = report_data(self.user, date(2026, 2, 1), date(2026, 2, 28))
        self.assertEqual(data["income"], Decimal("0.00"))
        self.assertEqual(data["expense"], Decimal("0.00"))

    def test_report_page(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("reports:report"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Динамика по месяцам")
