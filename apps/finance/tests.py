from datetime import date
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from .models import Account, Bank, Category, Transaction, Transfer


class FinanceModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("alice", password="pass12345")
        self.cash = Account.objects.create(
            user=self.user,
            name="Наличные",
            type=Account.Type.CASH,
            initial_balance=Decimal("1000.00"),
        )
        self.bank = Bank.objects.create(user=self.user, name="Тестовый банк")
        self.card = Account.objects.create(
            user=self.user,
            name="Карта",
            type=Account.Type.CARD,
            bank=self.bank,
            number="1234",
        )
        self.salary = Category.objects.create(
            user=self.user, name="Зарплата", kind=Category.Kind.INCOME
        )
        self.food = Category.objects.create(
            user=self.user, name="Продукты", kind=Category.Kind.EXPENSE
        )

    def test_balance_accounts_for_operations_and_transfers(self):
        Transaction.objects.create(
            user=self.user,
            account=self.cash,
            category=self.salary,
            kind=Category.Kind.INCOME,
            amount=Decimal("500.00"),
            date=date(2026, 1, 5),
        )
        Transaction.objects.create(
            user=self.user,
            account=self.cash,
            category=self.food,
            kind=Category.Kind.EXPENSE,
            amount=Decimal("200.00"),
            date=date(2026, 1, 6),
        )
        Transfer.objects.create(
            user=self.user,
            from_account=self.card,
            to_account=self.cash,
            amount=Decimal("100.00"),
            date=date(2026, 1, 7),
        )
        Transfer.objects.create(
            user=self.user,
            from_account=self.cash,
            to_account=self.card,
            amount=Decimal("50.00"),
            date=date(2026, 1, 8),
        )
        self.assertEqual(self.cash.balance, Decimal("1350.00"))
        self.assertEqual(self.card.balance, Decimal("-50.00"))

    def test_account_names_can_repeat(self):
        first = Account.objects.create(
            user=self.user, name="Повтор", type=Account.Type.CARD
        )
        second = Account.objects.create(
            user=self.user, name="Повтор", type=Account.Type.CARD
        )
        self.assertNotEqual(first.pk, second.pk)
        self.assertEqual(
            Account.objects.filter(user=self.user, name="Повтор").count(), 2
        )

    def test_account_display_name_includes_last_digits(self):
        self.assertEqual(self.card.display_name, "Карта (1234)")
        self.assertEqual(self.cash.display_name, "Наличные")

    def test_bank_account_type_requires_bank_and_number(self):
        account = Account(
            user=self.user,
            name="Счёт в банке",
            type=Account.Type.BANK_ACCOUNT,
        )
        with self.assertRaises(ValidationError) as context:
            account.full_clean()
        self.assertIn("bank", context.exception.message_dict)
        self.assertIn("number", context.exception.message_dict)

    def test_account_number_must_have_four_digits(self):
        account = Account(
            user=self.user,
            name="Карта",
            type=Account.Type.CARD,
            bank=self.bank,
            number="12",
        )
        with self.assertRaises(ValidationError) as context:
            account.full_clean()
        self.assertIn("number", context.exception.message_dict)

    def test_account_comment_is_optional(self):
        account = Account(
            user=self.user,
            name="Наличные",
            type=Account.Type.CASH,
            comment="Кошелёк",
        )
        account.full_clean()
        self.assertEqual(account.comment, "Кошелёк")

    def test_transaction_rejects_kind_mismatch(self):
        transaction = Transaction(
            user=self.user,
            account=self.cash,
            category=self.salary,
            kind=Category.Kind.EXPENSE,
            amount=Decimal("10.00"),
            date=date(2026, 1, 1),
        )
        with self.assertRaises(ValidationError):
            transaction.full_clean()

    def test_transaction_rejects_non_positive_amount(self):
        transaction = Transaction(
            user=self.user,
            account=self.cash,
            category=self.food,
            kind=Category.Kind.EXPENSE,
            amount=Decimal("0.00"),
            date=date(2026, 1, 1),
        )
        with self.assertRaises(ValidationError):
            transaction.full_clean()


class FinanceViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("bob", password="pass12345")
        self.client.force_login(self.user)
        self.bank = Bank.objects.create(user=self.user, name="Тестовый банк")
        self.account = Account.objects.create(user=self.user, name="Карта")
        self.category = Category.objects.create(
            user=self.user, name="Кафе", kind=Category.Kind.EXPENSE
        )

    def test_create_transaction_sets_kind_from_category(self):
        response = self.client.post(
            reverse("finance_operations:create"),
            {
                "account": self.account.pk,
                "category": self.category.pk,
                "amount": "250.00",
                "date": "2026-02-01",
                "comment": "Обед",
            },
        )
        self.assertRedirects(response, reverse("finance_operations:list"))
        transaction = Transaction.objects.get()
        self.assertEqual(transaction.kind, Category.Kind.EXPENSE)
        self.assertEqual(transaction.user, self.user)

    def test_operations_page_links_to_transfers_list(self):
        response = self.client.get(reverse("finance_operations:list"))
        content = response.content.decode()
        transfers_url = reverse("finance_operations:transfers")
        transfers_link = (
            f'<a class="btn btn-outline-secondary" href="{transfers_url}">Переводы</a>'
        )
        self.assertIn(transfers_link, content)
        self.assertLess(
            content.index(transfers_url),
            content.index(reverse("finance_operations:transfer_create")),
        )

    def test_create_account_view_sets_user(self):
        response = self.client.post(
            reverse("finance_accounts:create"),
            {
                "name": "Наличные",
                "type": "cash",
                "initial_balance": "500.00",
                "is_active": "on",
            },
        )
        self.assertRedirects(response, reverse("finance_accounts:list"))
        account = Account.objects.get(name="Наличные")
        self.assertEqual(account.user, self.user)
        self.assertEqual(account.balance, Decimal("500.00"))

    def test_create_account_view_allows_duplicate_names(self):
        for _ in range(2):
            response = self.client.post(
                reverse("finance_accounts:create"),
                {
                    "name": "Повтор",
                    "type": "cash",
                    "initial_balance": "0.00",
                    "is_active": "on",
                },
            )
            self.assertRedirects(response, reverse("finance_accounts:list"))
        self.assertEqual(
            Account.objects.filter(user=self.user, name="Повтор").count(), 2
        )

    def test_create_card_account_with_bank_number_and_comment(self):
        response = self.client.post(
            reverse("finance_accounts:create"),
            {
                "name": "Зарплатная карта",
                "type": "card",
                "bank": self.bank.pk,
                "number": "9876",
                "comment": "Основная",
                "initial_balance": "0.00",
                "is_active": "on",
            },
        )
        self.assertRedirects(response, reverse("finance_accounts:list"))
        account = Account.objects.get(name="Зарплатная карта")
        self.assertEqual(account.bank, self.bank)
        self.assertEqual(account.number, "9876")
        self.assertEqual(account.comment, "Основная")
        self.assertEqual(str(account), "Зарплатная карта (9876)")

    def test_card_account_without_bank_is_rejected(self):
        response = self.client.post(
            reverse("finance_accounts:create"),
            {
                "name": "Карта без банка",
                "type": "card",
                "number": "9876",
                "initial_balance": "0.00",
                "is_active": "on",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Выберите банк для этого типа счёта.")
        self.assertFalse(Account.objects.filter(name="Карта без банка").exists())

    def test_create_category_view_sets_user(self):
        response = self.client.post(
            reverse("finance_categories:create"),
            {"name": "Транспорт", "kind": "expense"},
        )
        self.assertRedirects(response, reverse("finance_categories:list"))
        category = Category.objects.get(name="Транспорт")
        self.assertEqual(category.user, self.user)

    def test_create_bank_view_sets_user(self):
        response = self.client.post(
            reverse("finance_banks:create"), {"name": "Сбер"}
        )
        self.assertRedirects(response, reverse("finance_banks:list"))
        bank = Bank.objects.get(name="Сбер")
        self.assertEqual(bank.user, self.user)

    def test_update_bank_view(self):
        bank = Bank.objects.create(user=self.user, name="Сбер")
        response = self.client.post(
            reverse("finance_banks:update", args=[bank.pk]), {"name": "ВТБ"}
        )
        self.assertRedirects(response, reverse("finance_banks:list"))
        bank.refresh_from_db()
        self.assertEqual(bank.name, "ВТБ")

    def test_bank_from_another_user_is_not_available(self):
        other = User.objects.create_user("frank", password="pass12345")
        bank = Bank.objects.create(user=other, name="Чужой банк")
        response = self.client.get(
            reverse("finance_banks:update", args=[bank.pk])
        )
        self.assertEqual(response.status_code, 404)

    def test_bank_name_is_unique_per_user(self):
        Bank.objects.create(user=self.user, name="Сбер")
        response = self.client.post(
            reverse("finance_banks:create"), {"name": "Сбер"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Банк с таким названием уже существует.")
        self.assertEqual(Bank.objects.filter(user=self.user, name="Сбер").count(), 1)

    def test_different_users_can_have_same_bank_name(self):
        other = User.objects.create_user("eve", password="pass12345")
        Bank.objects.create(user=self.user, name="Сбер")
        Bank.objects.create(user=other, name="Сбер")
        self.assertEqual(Bank.objects.filter(name="Сбер").count(), 2)

    def test_pages_require_login(self):
        self.client.logout()
        response = self.client.get(reverse("finance_accounts:list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("accounts:login"), response.url)

    def test_account_delete_is_protected_by_transactions(self):
        Transaction.objects.create(
            user=self.user,
            account=self.account,
            category=self.category,
            kind=Category.Kind.EXPENSE,
            amount=Decimal("10.00"),
            date=date(2026, 1, 1),
        )
        response = self.client.post(
            reverse("finance_accounts:delete", args=[self.account.pk]), follow=True
        )
        self.assertTrue(Account.objects.filter(pk=self.account.pk).exists())
        messages = [str(m) for m in response.context["messages"]]
        self.assertTrue(any("Нельзя удалить" in m for m in messages))
