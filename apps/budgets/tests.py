from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.finance.models import Account, Category, Transaction

from .models import Budget
from .services import budget_rows, spent_for_category


class BudgetServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("erin", password="pass12345")
        self.account = Account.objects.create(user=self.user, name="Карта")
        self.food = Category.objects.create(
            user=self.user, name="Продукты", kind=Category.Kind.EXPENSE
        )
        self.budget = Budget.objects.create(
            user=self.user,
            category=self.food,
            period=date(2026, 3, 1),
            limit_amount=Decimal("10000.00"),
        )

    def test_spent_only_counts_expenses_of_the_month(self):
        Transaction.objects.create(
            user=self.user,
            account=self.account,
            category=self.food,
            kind=Category.Kind.EXPENSE,
            amount=Decimal("2500.00"),
            date=date(2026, 3, 15),
        )
        Transaction.objects.create(
            user=self.user,
            account=self.account,
            category=self.food,
            kind=Category.Kind.EXPENSE,
            amount=Decimal("999.00"),
            date=date(2026, 4, 1),
        )
        self.assertEqual(
            spent_for_category(self.user, self.food, date(2026, 3, 1)),
            Decimal("2500.00"),
        )

    def test_budget_row_flags_overspend(self):
        Transaction.objects.create(
            user=self.user,
            account=self.account,
            category=self.food,
            kind=Category.Kind.EXPENSE,
            amount=Decimal("12000.00"),
            date=date(2026, 3, 10),
        )
        row = budget_rows(self.user, date(2026, 3, 1))[0]
        self.assertTrue(row["is_over"])
        self.assertEqual(row["remaining"], Decimal("-2000.00"))
        self.assertEqual(row["percent"], 120)

    def test_budget_form_page(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("budgets:create"))
        self.assertEqual(response.status_code, 200)
