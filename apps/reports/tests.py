from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.finance.models import Account, Category, Subcategory, Transaction, Transfer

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
        self.assertEqual(
            [row["category__name"] for row in data["expense_categories"]],
            ["Продукты"],
        )
        self.assertEqual(
            [row["category__name"] for row in data["income_categories"]],
            ["Зарплата"],
        )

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

    def test_report_page_has_period_shortcut_links(self):
        self.client.force_login(self.user)
        today = date.today()
        current_start = today.replace(day=1)
        if today.month == 12:
            current_end = date(today.year, 12, 31)
        else:
            current_end = date(today.year, today.month + 1, 1) - timedelta(days=1)
        previous_end = current_start - timedelta(days=1)
        previous_start = previous_end.replace(day=1)

        response = self.client.get(reverse("reports:report"))
        expected_periods = [
            ("Текущий месяц", current_start, current_end),
            ("Предыдущий месяц", previous_start, previous_end),
            ("Текущий год", date(today.year, 1, 1), date(today.year, 12, 31)),
            (
                "Предыдущий год",
                date(today.year - 1, 1, 1),
                date(today.year - 1, 12, 31),
            ),
        ]
        links = response.context["period_links"]
        self.assertEqual(len(links), 4)
        for link, (label, start, end) in zip(links, expected_periods):
            self.assertEqual(link["label"], label)
            self.assertEqual(link["start"], start)
            self.assertEqual(link["end"], end)
            self.assertContains(response, label)
            self.assertContains(
                response,
                f'href="?date_from={start:%Y-%m-%d}&amp;date_to={end:%Y-%m-%d}"',
                html=False,
            )

        link = links[0]
        page = self.client.get(
            reverse("reports:report"),
            {
                "date_from": link["start"].isoformat(),
                "date_to": link["end"].isoformat(),
            },
        )
        self.assertEqual(page.context["data"]["start"], link["start"])
        self.assertEqual(page.context["data"]["end"], link["end"])

    def test_report_page_has_separate_expense_and_income_category_blocks(self):
        self.client.force_login(self.user)
        Transaction.objects.create(
            user=self.user,
            account=self.account,
            category=self.food,
            kind=Category.Kind.EXPENSE,
            amount=Decimal("3000.00"),
            date=date(2026, 1, 12),
        )
        Transaction.objects.create(
            user=self.user,
            account=self.account,
            category=self.salary,
            kind=Category.Kind.INCOME,
            amount=Decimal("50000.00"),
            date=date(2026, 1, 10),
        )
        response = self.client.get(
            reverse("reports:report"),
            {"date_from": "2026-01-01", "date_to": "2026-01-31"},
        )
        content = response.content.decode()
        expense_pos = content.index("Категории расходов")
        income_pos = content.index("Категории доходов")
        self.assertLess(expense_pos, income_pos)
        expense_html = content[expense_pos:income_pos]
        income_html = content[income_pos:]
        self.assertIn("Продукты", expense_html)
        self.assertNotIn("Зарплата", expense_html)
        self.assertIn("Зарплата", income_html)
        self.assertNotIn("Продукты", income_html)
        self.assertNotIn("Разбивка по категориям", content)
        self.assertEqual(
            content.count('<th>Категория</th><th class="text-end">Сумма</th>'),
            2,
        )
        self.assertEqual(
            content.count("<th>Категория</th><th>Подкатегория</th>"), 2
        )
        self.assertIn('<span class="badge bg-danger">расход</span>', expense_html)
        self.assertIn('<span class="badge bg-success">доход</span>', income_html)
        self.assertNotIn('<span class="badge bg-success">доход</span>', expense_html)
        self.assertNotIn('<span class="badge bg-danger">расход</span>', income_html)

    def test_report_page_has_expense_and_income_subcategory_blocks(self):
        self.client.force_login(self.user)
        food_sub = Subcategory.objects.create(
            user=self.user, category=self.food, name="Кафе"
        )
        salary_sub = Subcategory.objects.create(
            user=self.user, category=self.salary, name="Премия"
        )
        Transaction.objects.create(
            user=self.user,
            account=self.account,
            category=self.food,
            subcategory=food_sub,
            kind=Category.Kind.EXPENSE,
            amount=Decimal("1500.00"),
            date=date(2026, 1, 12),
        )
        Transaction.objects.create(
            user=self.user,
            account=self.account,
            category=self.salary,
            subcategory=salary_sub,
            kind=Category.Kind.INCOME,
            amount=Decimal("10000.00"),
            date=date(2026, 1, 10),
        )
        response = self.client.get(
            reverse("reports:report"),
            {"date_from": "2026-01-01", "date_to": "2026-01-31"},
        )
        content = response.content.decode()
        expense_pos = content.index("Подкатегории расходов")
        income_pos = content.index("Подкатегории доходов")
        self.assertLess(expense_pos, income_pos)
        expense_html = content[expense_pos:income_pos]
        income_html = content[income_pos:]
        self.assertIn("Кафе", expense_html)
        self.assertIn("Продукты", expense_html)
        self.assertIn("1500,00", expense_html)
        self.assertIn('<span class="badge bg-danger">расход</span>', expense_html)
        self.assertNotIn("Премия", expense_html)
        self.assertIn("Премия", income_html)
        self.assertIn("Зарплата", income_html)
        self.assertIn("10000,00", income_html)
        self.assertIn('<span class="badge bg-success">доход</span>', income_html)
        self.assertNotIn("Кафе", income_html)
        data = response.context["data"]
        self.assertEqual(len(data["expense_subcategories"]), 1)
        self.assertEqual(len(data["income_subcategories"]), 1)
