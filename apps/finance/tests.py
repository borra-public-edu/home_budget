from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from .forms import AccountForm
from .models import Account, Bank, Category, Transaction, Transfer
from .services import account_balance_history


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

    def test_account_balance_history_ends_with_opening_balance(self):
        history = account_balance_history(self.cash)

        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["kind"], "opening")
        self.assertEqual(history[0]["date"], self.cash.opened_at)
        self.assertEqual(history[0]["category"], "Начальный баланс")
        self.assertEqual(history[0]["balance"], Decimal("1000.00"))

    def test_account_balance_history_includes_operations_and_transfers(self):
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

        history = account_balance_history(self.cash)

        self.assertEqual(
            [row["kind"] for row in history],
            ["transfer_out", "transfer_in", "expense", "income", "opening"],
        )
        self.assertEqual(
            [row["balance"] for row in history],
            [
                Decimal("1350.00"),
                Decimal("1400.00"),
                Decimal("1300.00"),
                Decimal("1500.00"),
                Decimal("1000.00"),
            ],
        )
        self.assertEqual(history[0]["balance"], self.cash.balance)
        self.assertEqual(history[3]["category"], "Зарплата")
        self.assertEqual(history[2]["category"], "Продукты")
        self.assertEqual(
            history[1]["category"], "Перевод со счёта «Карта (1234)»"
        )
        self.assertEqual(
            history[0]["category"], "Перевод на счёт «Карта (1234)»"
        )
        self.assertEqual(history[-1]["kind"], "opening")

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
                "opened_at": "2026-01-01",
                "initial_balance": "500.00",
                "is_active": "on",
            },
        )
        self.assertRedirects(response, reverse("finance_accounts:list"))
        account = Account.objects.get(name="Наличные")
        self.assertEqual(account.user, self.user)
        self.assertEqual(account.opened_at, date(2026, 1, 1))
        self.assertEqual(account.balance, Decimal("500.00"))

    def test_create_account_view_allows_duplicate_names(self):
        for _ in range(2):
            response = self.client.post(
                reverse("finance_accounts:create"),
                {
                    "name": "Повтор",
                    "type": "cash",
                    "opened_at": "2026-01-01",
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
                "opened_at": "2026-02-03",
                "comment": "Основная",
                "initial_balance": "0.00",
                "is_active": "on",
            },
        )
        self.assertRedirects(response, reverse("finance_accounts:list"))
        account = Account.objects.get(name="Зарплатная карта")
        self.assertEqual(account.bank, self.bank)
        self.assertEqual(account.number, "9876")
        self.assertEqual(account.opened_at, date(2026, 2, 3))
        self.assertEqual(account.comment, "Основная")
        self.assertEqual(str(account), "Зарплатная карта (9876)")

    def test_card_account_without_bank_is_rejected(self):
        response = self.client.post(
            reverse("finance_accounts:create"),
            {
                "name": "Карта без банка",
                "type": "card",
                "number": "9876",
                "opened_at": "2026-01-01",
                "initial_balance": "0.00",
                "is_active": "on",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Выберите банк для этого типа счёта.")
        self.assertFalse(Account.objects.filter(name="Карта без банка").exists())

    def test_account_list_shows_opening_date(self):
        account = Account.objects.create(
            user=self.user,
            name="Старый счёт",
            type=Account.Type.CASH,
            opened_at=date(2024, 5, 17),
        )

        response = self.client.get(reverse("finance_accounts:list"))

        self.assertContains(response, "Дата открытия")
        self.assertContains(response, "17.05.2024")
        self.assertContains(response, account.display_name)

    def test_account_list_links_to_history(self):
        response = self.client.get(reverse("finance_accounts:list"))

        self.assertContains(
            response,
            reverse("finance_accounts:history", args=[self.account.pk]),
        )
        self.assertContains(response, "История")

    def test_banks_link_moved_from_navbar_to_accounts_page(self):
        nav_response = self.client.get(reverse("dashboard"))
        nav_content = nav_response.content.decode()
        banks_url = reverse("finance_banks:list")
        self.assertNotIn(f'class="nav-link" href="{banks_url}"', nav_content)

        accounts_response = self.client.get(reverse("finance_accounts:list"))
        accounts_content = accounts_response.content.decode()
        self.assertIn(f'href="{banks_url}"', accounts_content)
        self.assertIn(">Банки</a>", accounts_content)
        self.assertLess(
            accounts_content.index(">Банки</a>"),
            accounts_content.index(">+ Счёт</a>"),
        )

    def test_account_history_page_shows_opening_and_operations(self):
        self.account.initial_balance = Decimal("500.00")
        self.account.save(update_fields=["initial_balance"])
        Transaction.objects.create(
            user=self.user,
            account=self.account,
            category=self.category,
            kind=Category.Kind.EXPENSE,
            amount=Decimal("250.00"),
            date=date(2026, 2, 1),
            comment="Обед",
        )

        response = self.client.get(
            reverse("finance_accounts:history", args=[self.account.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "История баланса")
        self.assertContains(response, "Начальный баланс")
        self.assertContains(response, self.category.name)
        self.assertContains(response, "Обед")
        self.assertContains(response, "500,00")
        self.assertContains(response, "250,00")
        content = response.content.decode()
        self.assertLess(content.index("Обед"), content.index("Начальный баланс"))

    def test_account_history_is_private(self):
        other = User.objects.create_user("history-owner", password="pass12345")
        self.client.force_login(other)

        response = self.client.get(
            reverse("finance_accounts:history", args=[self.account.pk])
        )

        self.assertEqual(response.status_code, 404)

    def test_create_account_form_excludes_deposit_type(self):
        response = self.client.get(reverse("finance_accounts:create"))

        self.assertNotContains(response, '<option value="deposit"')

    def test_deposit_account_cannot_be_created_from_account_form(self):
        response = self.client.post(
            reverse("finance_accounts:create"),
            {
                "name": "Вклад через счёт",
                "type": "deposit",
                "bank": self.bank.pk,
                "number": "1234",
                "opened_at": "2026-01-01",
                "initial_balance": "1000.00",
                "is_active": "on",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(
            Account.objects.filter(name="Вклад через счёт").exists()
        )

    def test_account_form_has_comment_as_last_field(self):
        form = AccountForm(self.user)

        self.assertEqual(list(form.fields)[-1], "comment")

    def test_account_list_defaults_to_active_and_hides_initial_balance(self):
        Account.objects.create(
            user=self.user,
            name="Закрытый счёт",
            type=Account.Type.CASH,
            initial_balance=Decimal("123.45"),
            is_active=False,
        )
        response = self.client.get(reverse("finance_accounts:list"))
        content = response.content.decode()
        self.assertContains(response, "<td>Карта</td>", html=False)
        self.assertNotContains(response, "Закрытый счёт")
        self.assertNotContains(response, "<th>Начальный</th>")
        self.assertNotContains(response, "fw-semibold")
        self.assertIn('<option value="active" selected>', content)

        all_response = self.client.get(
            reverse("finance_accounts:list"), {"status": ""}
        )
        self.assertContains(all_response, "Закрытый счёт")
        closed_response = self.client.get(
            reverse("finance_accounts:list"), {"status": "closed"}
        )
        self.assertContains(closed_response, "Закрытый счёт")
        self.assertNotContains(closed_response, "<td>Карта</td>", html=False)

    def test_account_list_filters_by_type_bank_and_status(self):
        Account.objects.create(
            user=self.user,
            name="Карта Сбера",
            type=Account.Type.CARD,
            bank=self.bank,
            number="1111",
            is_active=True,
        )
        Account.objects.create(
            user=self.user,
            name="Закрытая карта",
            type=Account.Type.CARD,
            bank=self.bank,
            number="2222",
            is_active=False,
        )
        other_bank = Bank.objects.create(user=self.user, name="Другой банк")
        Account.objects.create(
            user=self.user,
            name="Карта другого банка",
            type=Account.Type.CARD,
            bank=other_bank,
            number="3333",
            is_active=True,
        )

        response = self.client.get(
            reverse("finance_accounts:list"),
            {"type": "card", "bank": self.bank.pk, "status": "active"},
        )

        self.assertContains(response, "Карта Сбера")
        self.assertNotContains(response, "Закрытая карта")
        self.assertNotContains(response, "Карта другого банка")

        response = self.client.get(
            reverse("finance_accounts:list"), {"status": "closed"}
        )

        self.assertContains(response, "Закрытая карта")
        self.assertNotContains(response, "Карта Сбера")

    def test_category_list_filters_by_kind_and_status(self):
        Category.objects.create(
            user=self.user,
            name="Зарплата",
            kind=Category.Kind.INCOME,
        )
        Category.objects.create(
            user=self.user,
            name="Старая категория",
            kind=Category.Kind.INCOME,
            is_archived=True,
        )

        response = self.client.get(
            reverse("finance_categories:list"),
            {"kind": "income", "status": "active"},
        )

        self.assertContains(response, "Зарплата")
        self.assertNotContains(response, "Старая категория")
        self.assertNotContains(response, self.category.name)

        response = self.client.get(
            reverse("finance_categories:list"), {"status": "archived"}
        )

        self.assertContains(response, "Старая категория")
        self.assertNotContains(response, "Зарплата")

    def test_dashboard_accounts_blocks_filter_limit_and_links(self):
        card = Account.objects.create(
            user=self.user,
            name="А Карта дашборда",
            type=Account.Type.CARD,
            bank=self.bank,
            number="4444",
            is_active=True,
        )
        cash = Account.objects.create(
            user=self.user,
            name="А Наличные дашборда",
            type=Account.Type.CASH,
            is_active=True,
        )
        bank_account = Account.objects.create(
            user=self.user,
            name="А Банковский дашборда",
            type=Account.Type.BANK_ACCOUNT,
            bank=self.bank,
            number="6666",
            is_active=True,
        )
        other = Account.objects.create(
            user=self.user,
            name="А Другое дашборда",
            type=Account.Type.OTHER,
            is_active=True,
        )
        deposit = Account.objects.create(
            user=self.user,
            name="Вклад дашборда",
            type=Account.Type.DEPOSIT,
            bank=self.bank,
            number="5555",
            is_active=True,
        )
        savings = Account.objects.create(
            user=self.user,
            name="Накопительный дашборда",
            type=Account.Type.SAVINGS,
            bank=self.bank,
            number="7777",
            is_active=True,
        )
        closed = Account.objects.create(
            user=self.user,
            name="Закрытый счёт",
            type=Account.Type.CASH,
            is_active=False,
        )
        for index in range(7):
            Account.objects.create(
                user=self.user,
                name=f"Б Карта {index}",
                type=Account.Type.CARD,
                bank=self.bank,
                number=f"10{index:02d}",
            )
            Account.objects.create(
                user=self.user,
                name=f"Б Наличные {index}",
                type=Account.Type.CASH,
            )
            Account.objects.create(
                user=self.user,
                name=f"Б Банковский {index}",
                type=Account.Type.BANK_ACCOUNT,
                bank=self.bank,
                number=f"20{index:02d}",
            )

        response = self.client.get(reverse("dashboard"))
        content = response.content.decode()

        cards = response.context["card_accounts"]
        cash_accounts = response.context["cash_accounts"]
        other_accounts = response.context["other_accounts"]
        self.assertEqual(len(cards), 6)
        self.assertEqual(len(cash_accounts), 6)
        self.assertEqual(len(other_accounts), 6)
        self.assertEqual(cards[0], card)
        self.assertEqual(cash_accounts[0], cash)
        self.assertEqual(
            {other_accounts[0], other_accounts[1]}, {bank_account, other}
        )
        for account in cards:
            self.assertEqual(account.type, Account.Type.CARD)
            self.assertTrue(account.is_active)
        for account in cash_accounts:
            self.assertEqual(account.type, Account.Type.CASH)
            self.assertTrue(account.is_active)
        for account in other_accounts:
            self.assertIn(
                account.type,
                {Account.Type.BANK_ACCOUNT, Account.Type.OTHER},
            )
            self.assertTrue(account.is_active)
        self.assertNotIn(deposit, cards + cash_accounts + other_accounts)
        self.assertNotIn(savings, cards + cash_accounts + other_accounts)
        self.assertNotIn(closed, cards + cash_accounts + other_accounts)

        header_pos = content.index("Обзор за")
        cards_pos = content.index("<span>Карты</span>")
        cash_pos = content.index("<span>Наличные</span>")
        accounts_pos = content.index("<span>Счета</span>")
        self.assertGreater(cards_pos, header_pos)
        self.assertLess(cards_pos, cash_pos)
        self.assertLess(cash_pos, accounts_pos)
        self.assertLess(accounts_pos, content.index("Последние операции"))

        self.assertContains(response, "Все карты")
        self.assertContains(response, "Все наличные")
        self.assertContains(response, "Все счета")
        accounts_url = reverse("finance_accounts:list")
        self.assertContains(
            response, f'href="{accounts_url}?type=card&status=active"'
        )
        self.assertContains(
            response, f'href="{accounts_url}?type=cash&status=active"'
        )
        self.assertContains(response, f'href="{accounts_url}"')
        for account in [card, cash, bank_account, other]:
            self.assertContains(
                response,
                reverse("finance_accounts:history", args=[account.pk]),
            )
        self.assertEqual(
            content.count(
                '<th>Счёт</th><th>Тип</th><th>Банк</th><th class="text-end">Баланс</th>'
            ),
            2,
        )
        self.assertEqual(
            content.count(
                '<th>Счёт</th><th>Тип</th><th class="text-end">Баланс</th>'
            ),
            1,
        )
        self.assertContains(response, self.bank.name)

        filtered = self.client.get(
            reverse("finance_accounts:list"),
            {"type": "card", "status": "active"},
        )
        self.assertEqual(filtered.context["account_type"], "card")
        self.assertEqual(filtered.context["status"], "active")
        self.assertTrue(
            all(
                account.type == Account.Type.CARD and account.is_active
                for account in filtered.context["accounts"]
            )
        )

    def test_dashboard_recent_operations_limit_is_15(self):
        for index in range(20):
            Transaction.objects.create(
                user=self.user,
                account=self.account,
                category=self.category,
                kind=Category.Kind.EXPENSE,
                amount=Decimal("10.00"),
                date=date.today(),
                comment=f"Операция {index}",
            )
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(len(response.context["recent"]), 15)

    def test_dashboard_highlights_deposits_closing_within_three_days(self):
        from apps.deposits.models import Deposit, DepositTerm

        soon_account = Account.objects.create(
            user=self.user,
            name="Скорый вклад",
            type=Account.Type.DEPOSIT,
            bank=self.bank,
            number="8101",
        )
        soon_deposit = Deposit.objects.create(
            user=self.user, account=soon_account, term_days=30
        )
        DepositTerm.objects.create(
            deposit=soon_deposit,
            start_date=date.today() - timedelta(days=28),
            end_date=date.today() + timedelta(days=2),
            interest_rate=Decimal("10"),
        )
        later_account = Account.objects.create(
            user=self.user,
            name="Поздний вклад",
            type=Account.Type.DEPOSIT,
            bank=self.bank,
            number="8102",
        )
        later_deposit = Deposit.objects.create(
            user=self.user, account=later_account, term_days=30
        )
        DepositTerm.objects.create(
            deposit=later_deposit,
            start_date=date.today(),
            end_date=date.today() + timedelta(days=5),
            interest_rate=Decimal("10"),
        )

        response = self.client.get(reverse("dashboard"))
        deposits = response.context["deposits"]
        self.assertTrue(deposits[0].is_soon)
        self.assertFalse(deposits[1].is_soon)
        content = response.content.decode()
        self.assertIn(
            'style="background-color: #ffdb8b;"', content
        )
        self.assertEqual(
            content.count('style="background-color: #ffdb8b;"'), 1
        )
        soon_pos = content.index("Скорый вклад (8101)")
        style_pos = content.index('style="background-color: #ffdb8b;"')
        self.assertLess(style_pos, soon_pos)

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
