from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .forms import SubcategoryForm, TransactionForm
from .models import Account, Category, Subcategory, Transaction


class SubcategoryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("subuser", password="pass12345")
        self.client.force_login(self.user)
        self.account = Account.objects.create(
            user=self.user,
            name="Кошелёк",
            type=Account.Type.CASH,
            initial_balance=Decimal("1000.00"),
        )
        self.transport = Category.objects.create(
            user=self.user, name="Проезд", kind=Category.Kind.EXPENSE
        )
        self.salary = Category.objects.create(
            user=self.user, name="Зарплата", kind=Category.Kind.INCOME
        )
        self.bus = Subcategory.objects.create(
            user=self.user, category=self.transport, name="Автобус"
        )

    def test_category_can_have_multiple_subcategories_or_none(self):
        Subcategory.objects.create(
            user=self.user, category=self.transport, name="Трамвай"
        )
        self.assertEqual(self.transport.subcategories.count(), 2)
        self.assertEqual(self.salary.subcategories.count(), 0)
        self.assertEqual(self.bus.category, self.transport)
        self.assertEqual(str(self.bus), "Проезд — Автобус")

    def test_category_list_has_subcategory_buttons(self):
        response = self.client.get(reverse("finance_categories:list"))
        self.assertContains(response, "Подкатегории")
        self.assertContains(response, "+ Подкатегория")
        self.assertContains(
            response, reverse("finance_categories:subcategory_list")
        )
        self.assertContains(
            response, reverse("finance_categories:subcategory_create")
        )

    def test_create_subcategory_view_and_list(self):
        response = self.client.post(
            reverse("finance_categories:subcategory_create"),
            {"category": self.transport.pk, "name": "Такси"},
        )
        self.assertRedirects(
            response, reverse("finance_categories:subcategory_list")
        )
        subcategory = Subcategory.objects.get(name="Такси")
        self.assertEqual(subcategory.user, self.user)
        self.assertEqual(subcategory.category, self.transport)

        page = self.client.get(reverse("finance_categories:subcategory_list"))
        self.assertContains(page, "Такси")
        self.assertContains(page, self.transport.name)
        self.assertContains(page, "Автобус")
        self.assertContains(
            page, reverse("finance_categories:subcategory_create")
        )

    def test_duplicate_subcategory_in_same_category_is_rejected(self):
        response = self.client.post(
            reverse("finance_categories:subcategory_create"),
            {"category": self.transport.pk, "name": "автобус"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, "Такая подкатегория уже есть у этой категории."
        )
        self.assertEqual(
            Subcategory.objects.filter(category=self.transport).count(), 1
        )

    def test_same_subcategory_name_allowed_under_different_category(self):
        response = self.client.post(
            reverse("finance_categories:subcategory_create"),
            {"category": self.salary.pk, "name": "Автобус"},
        )
        self.assertRedirects(
            response, reverse("finance_categories:subcategory_list")
        )
        self.assertEqual(
            Subcategory.objects.filter(name="Автобус").count(), 2
        )

    def test_transaction_create_with_subcategory(self):
        response = self.client.post(
            reverse("finance_operations:create"),
            {
                "account": self.account.pk,
                "category": self.transport.pk,
                "subcategory": self.bus.pk,
                "amount": "55.00",
                "date": date.today().isoformat(),
                "comment": "Поездка",
            },
        )
        self.assertRedirects(response, reverse("finance_operations:list"))
        transaction = Transaction.objects.get()
        self.assertEqual(transaction.category, self.transport)
        self.assertEqual(transaction.subcategory, self.bus)
        self.assertEqual(transaction.kind, Category.Kind.EXPENSE)

    def test_transaction_create_without_subcategory(self):
        response = self.client.post(
            reverse("finance_operations:create"),
            {
                "account": self.account.pk,
                "category": self.salary.pk,
                "amount": "500.00",
                "date": date.today().isoformat(),
            },
        )
        self.assertRedirects(response, reverse("finance_operations:list"))
        transaction = Transaction.objects.get()
        self.assertEqual(transaction.category, self.salary)
        self.assertIsNone(transaction.subcategory)
        self.assertEqual(transaction.kind, Category.Kind.INCOME)

    def test_transaction_form_rejects_subcategory_from_other_category(self):
        salary_sub = Subcategory.objects.create(
            user=self.user, category=self.salary, name="Премия"
        )
        form = TransactionForm(
            self.user,
            data={
                "account": self.account.pk,
                "category": self.transport.pk,
                "subcategory": salary_sub.pk,
                "amount": "100.00",
                "date": date.today().isoformat(),
                "comment": "",
            },
        )
        self.assertFalse(form.is_valid())
        self.assertIn("subcategory", form.errors)

        response = self.client.post(
            reverse("finance_operations:create"),
            {
                "account": self.account.pk,
                "category": self.transport.pk,
                "subcategory": salary_sub.pk,
                "amount": "100.00",
                "date": date.today().isoformat(),
                "comment": "",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Transaction.objects.exists())

    def test_transaction_list_and_history_show_subcategory(self):
        transaction = Transaction.objects.create(
            user=self.user,
            account=self.account,
            category=self.transport,
            subcategory=self.bus,
            kind=Transaction.Kind.EXPENSE,
            amount=Decimal("40.00"),
            date=date.today(),
        )
        listing = self.client.get(reverse("finance_operations:list"))
        self.assertContains(listing, "Проезд / Автобус")
        history = self.client.get(
            reverse("finance_accounts:history", args=[self.account.pk])
        )
        self.assertContains(history, "Проезд / Автобус")

    def test_update_and_delete_subcategory(self):
        response = self.client.post(
            reverse("finance_categories:subcategory_update", args=[self.bus.pk]),
            {"category": self.transport.pk, "name": "Метро"},
        )
        self.assertRedirects(
            response, reverse("finance_categories:subcategory_list")
        )
        self.bus.refresh_from_db()
        self.assertEqual(self.bus.name, "Метро")

        response = self.client.post(
            reverse("finance_categories:subcategory_delete", args=[self.bus.pk])
        )
        self.assertRedirects(
            response, reverse("finance_categories:subcategory_list")
        )
        self.assertFalse(Subcategory.objects.filter(pk=self.bus.pk).exists())

    def test_delete_subcategory_with_transactions_is_protected(self):
        Transaction.objects.create(
            user=self.user,
            account=self.account,
            category=self.transport,
            subcategory=self.bus,
            kind=Transaction.Kind.EXPENSE,
            amount=Decimal("40.00"),
            date=date.today(),
        )
        response = self.client.post(
            reverse("finance_categories:subcategory_delete", args=[self.bus.pk]),
            follow=True,
        )
        self.assertTrue(Subcategory.objects.filter(pk=self.bus.pk).exists())
        messages = [str(message) for message in response.context["messages"]]
        self.assertTrue(any("Нельзя удалить подкатегорию" in m for m in messages))

    def test_subcategory_pages_are_private(self):
        other = User.objects.create_user("othersub", password="pass12345")
        self.client.force_login(other)
        page = self.client.get(reverse("finance_categories:subcategory_list"))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, "Автобус")
        self.assertEqual(
            self.client.get(
                reverse(
                    "finance_categories:subcategory_update", args=[self.bus.pk]
                )
            ).status_code,
            404,
        )
        form = SubcategoryForm(other)
        self.assertEqual(list(form.fields["category"].queryset), [])
