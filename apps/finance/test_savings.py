from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from unittest.mock import patch

from .models import (
    Account,
    Bank,
    Category,
    SavingsAccount,
    SavingsPayout,
    Transaction,
    Transfer,
)
from .services import (
    calculate_savings_income,
    last_day_of_month,
    pay_savings_interest,
    savings_current_period,
    savings_next_payout,
    set_savings_rate,
)

FIXED_TODAY = date(2026, 1, 15)


class SavingsAccountTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("sav", password="pass12345")
        self.client.force_login(self.user)
        self.bank = Bank.objects.create(user=self.user, name="Банк")
        self.account = Account.objects.create(
            user=self.user,
            name="Копилка",
            type=Account.Type.SAVINGS,
            bank=self.bank,
            number="1234",
            opened_at=date(2025, 12, 14),
            initial_balance=Decimal("0.00"),
            comment="Для отпуска",
        )
        self.savings = SavingsAccount.objects.create(
            account=self.account,
            payout_day=SavingsAccount.PayoutDay.OPENING,
            interest_method=SavingsAccount.InterestMethod.DAILY,
        )
        self.savings.rates.create(rate=Decimal("10.000"), effective_date=date(2025, 12, 14))

    def _add_transfer_in(self, amount, on_date):
        source = Account.objects.create(
            user=self.user, name=f"Источник {on_date} {amount}", type=Account.Type.CASH
        )
        Transfer.objects.create(
            user=self.user,
            from_account=source,
            to_account=self.account,
            amount=Decimal(str(amount)),
            date=on_date,
        )

    def test_savings_account_requires_bank_and_number(self):
        from django.core.exceptions import ValidationError

        account = Account(
            user=self.user, name="Плохой", type=Account.Type.SAVINGS
        )
        with self.assertRaises(ValidationError) as ctx:
            account.full_clean()
        self.assertIn("bank", ctx.exception.message_dict)
        self.assertIn("number", ctx.exception.message_dict)

    def test_regular_account_form_excludes_savings_type(self):
        from .forms import AccountForm

        form = AccountForm(self.user)
        values = [choice[0] for choice in form.fields["type"].choices]
        self.assertNotIn(Account.Type.SAVINGS, values)
        self.assertNotIn(Account.Type.DEPOSIT, values)

    def test_create_savings_account_view_sets_all_fields(self):
        response = self.client.post(
            reverse("finance_accounts:savings_create"),
            {
                "opened_at": "2026-01-01",
                "name": "Накопительный",
                "bank": self.bank.pk,
                "number": "5678",
                "initial_balance": "10000.00",
                "rate": "12.5",
                "interest_method": "min_monthly",
                "payout_day": "month_end",
                "comment": "Для отпуска",
            },
        )
        account = Account.objects.get(name="Накопительный")
        self.assertRedirects(
            response, reverse("finance_accounts:savings_detail", args=[account.pk])
        )
        self.assertEqual(account.type, Account.Type.SAVINGS)
        self.assertEqual(account.balance, Decimal("10000.00"))
        self.assertEqual(account.savings.interest_method, "min_monthly")
        self.assertEqual(account.savings.payout_day, "month_end")
        self.assertEqual(account.savings.rates.get().rate, Decimal("12.500"))
        self.assertEqual(account.comment, "Для отпуска")

    def test_create_savings_form_has_expected_fields(self):
        from .forms import SavingsAccountForm

        form = SavingsAccountForm(self.user)
        self.assertEqual(
            list(form.fields),
            [
                "opened_at",
                "name",
                "bank",
                "number",
                "initial_balance",
                "rate",
                "interest_method",
                "payout_day",
                "comment",
            ],
        )

    def test_next_payout_dates_for_opening_day(self):
        self.assertEqual(savings_next_payout(self.savings), date(2026, 1, 14))

    def test_next_payout_uses_last_day_for_short_months(self):
        account = Account.objects.create(
            user=self.user,
            name="31-й",
            type=Account.Type.SAVINGS,
            bank=self.bank,
            number="1111",
            opened_at=date(2025, 1, 31),
        )
        savings = SavingsAccount.objects.create(
            account=account,
            payout_day=SavingsAccount.PayoutDay.OPENING,
            interest_method=SavingsAccount.InterestMethod.DAILY,
        )
        savings.rates.create(rate=Decimal("10"), effective_date=date(2025, 1, 31))
        self.assertEqual(savings_next_payout(savings), date(2025, 2, 28))
        account.opened_at = date(2024, 1, 31)
        account.save(update_fields=["opened_at"])
        self.assertEqual(savings_next_payout(savings), date(2024, 2, 29))

    def test_next_payout_uses_month_end_option(self):
        self.savings.payout_day = SavingsAccount.PayoutDay.MONTH_END
        self.savings.save(update_fields=["payout_day"])
        self.assertEqual(savings_next_payout(self.savings), date(2025, 12, 31))

    def test_daily_interest_uses_end_of_day_balance_and_changing_rate(self):
        # Открыт 14.12.2025, период до 14.01.2026 = 31 день.
        self._add_transfer_in("10000.00", date(2025, 12, 14))
        self._add_transfer_in("20000.00", date(2025, 12, 20))
        set_savings_rate(self.savings, Decimal("20"), date(2026, 1, 1))
        period = savings_current_period(self.savings, FIXED_TODAY)
        self.assertEqual(period["period_start"], date(2025, 12, 14))
        self.assertEqual(period["period_end"], date(2026, 1, 14))
        amount = calculate_savings_income(
            self.savings, period["period_start"], period["period_end"]
        )
        # 14.12–31.12: 18 дней по 10000 под 10%
        # 20.12–31.12: 12 дней дополнительно 20000 под 10%
        # 01.01–13.01: 13 дней по 30000 под 20%
        expected = (
            Decimal("10000") * Decimal("10") / Decimal("100") * 18 / Decimal("365")
            + Decimal("20000") * Decimal("10") / Decimal("100") * 12 / Decimal("365")
            + Decimal("30000") * Decimal("20") / Decimal("100") * 13 / Decimal("365")
        ).quantize(Decimal("0.01"))
        self.assertEqual(amount, expected)

    def test_min_monthly_interest_uses_min_balance_and_payout_date_rate(self):
        self.savings.interest_method = SavingsAccount.InterestMethod.MIN_MONTHLY
        self.savings.save(update_fields=["interest_method"])
        self._add_transfer_in("100.00", date(2025, 12, 14))
        self._add_transfer_in("99900.00", date(2025, 12, 20))
        # Баланс до 20.12 был 100, затем 100000. Минимум за период 14.12–14.01 — 100.
        set_savings_rate(self.savings, Decimal("8"), date(2026, 1, 10))
        amount = calculate_savings_income(
            self.savings, date(2025, 12, 14), date(2026, 1, 14)
        )
        expected = (
            Decimal("100") * Decimal("8") / Decimal("100") * 31 / Decimal("365")
        ).quantize(Decimal("0.01"))
        self.assertEqual(amount, expected)

    def test_pay_interest_creates_income_transaction_and_capitalizes(self):
        self.account.initial_balance = Decimal("100000.00")
        self.account.save(update_fields=["initial_balance"])
        payout = pay_savings_interest(self.savings, today=FIXED_TODAY)
        self.assertEqual(payout.period_start, date(2025, 12, 14))
        self.assertEqual(payout.period_end, date(2026, 1, 14))
        self.assertGreater(payout.amount, Decimal("0"))
        self.assertEqual(payout.calculated_amount, payout.amount)
        self.assertEqual(self.account.balance, Decimal("100000.00") + payout.amount)
        transaction = Transaction.objects.get(account=self.account)
        self.assertEqual(transaction.kind, Category.Kind.INCOME)
        self.assertEqual(transaction.category.name, "Проценты по вкладам")
        self.assertEqual(transaction.date, date(2026, 1, 14))

    def test_pay_interest_manual_amount(self):
        self.account.initial_balance = Decimal("100000.00")
        self.account.save(update_fields=["initial_balance"])
        payout = pay_savings_interest(
            self.savings, Decimal("777.77"), today=FIXED_TODAY
        )
        self.assertEqual(payout.amount, Decimal("777.77"))
        self.assertNotEqual(payout.calculated_amount, payout.amount)
        self.assertEqual(self.account.balance, Decimal("100777.77"))

    def test_pay_interest_zero_creates_no_transaction(self):
        payout = pay_savings_interest(
            self.savings, Decimal("0"), today=FIXED_TODAY
        )
        self.assertEqual(payout.amount, Decimal("0.00"))
        self.assertIsNone(payout.transaction)
        self.assertFalse(Transaction.objects.exists())

    def test_pay_before_due_date_is_rejected(self):
        with self.assertRaises(ValueError):
            pay_savings_interest(self.savings, today=date(2026, 1, 10))

    def test_second_payout_for_same_period_is_rejected(self):
        self.account.initial_balance = Decimal("100000.00")
        self.account.save(update_fields=["initial_balance"])
        pay_savings_interest(self.savings, today=FIXED_TODAY)
        with self.assertRaises(ValueError):
            pay_savings_interest(self.savings, today=FIXED_TODAY)

    def test_payout_view_shows_calculated_and_accepts_manual_amount(self):
        self.account.initial_balance = Decimal("100000.00")
        self.account.save(update_fields=["initial_balance"])
        page = self.client.get(
            reverse("finance_accounts:savings_detail", args=[self.account.pk])
        )
        self.assertContains(page, "Выплатить проценты")
        self.assertContains(page, "Расчётная сумма дохода")
        response = self.client.post(
            reverse("finance_accounts:savings_payout", args=[self.account.pk]),
            {"amount": "555.55"},
        )
        self.assertRedirects(
            response, reverse("finance_accounts:savings_detail", args=[self.account.pk])
        )
        payout = SavingsPayout.objects.get()
        self.assertEqual(payout.amount, Decimal("555.55"))

    def test_detail_before_due_date_has_no_payout_form(self):
        # Счёт открыт 14.12.2025, текущая дата — 15.12.2025? Нет: дата в системе
        # уже позже 14.01.2026, поэтому проверяем через явный период.
        response = self.client.get(
            reverse("finance_accounts:savings_detail", args=[self.account.pk])
        )
        # Для проверки «ещё не наступила» используем свежий счёт с будущей датой.
        fresh = Account.objects.create(
            user=self.user,
            name="Свежий",
            type=Account.Type.SAVINGS,
            bank=self.bank,
            number="3333",
            opened_at=date.today(),
        )
        SavingsAccount.objects.create(
            account=fresh,
            payout_day=SavingsAccount.PayoutDay.OPENING,
            interest_method=SavingsAccount.InterestMethod.DAILY,
        ).rates.create(rate=Decimal("10"), effective_date=date.today())
        response = self.client.get(
            reverse("finance_accounts:savings_detail", args=[fresh.pk])
        )
        self.assertNotContains(response, "Выплатить проценты")
        self.assertContains(response, "Расчётная дата выплаты ещё не наступила")

    def test_rate_change_view_and_history(self):
        self.client.post(
            reverse("finance_accounts:savings_rate", args=[self.account.pk]),
            {"rate": "15", "effective_date": "2026-01-01"},
        )
        rates = list(
            self.savings.rates.order_by("-effective_date").values_list(
                "rate", "effective_date"
            )
        )
        self.assertEqual(
            rates,
            [
                (Decimal("15.000"), date(2026, 1, 1)),
                (Decimal("10.000"), date(2025, 12, 14)),
            ],
        )
        page = self.client.get(
            reverse("finance_accounts:savings_detail", args=[self.account.pk])
        )
        self.assertContains(page, "История ставок")
        self.assertContains(page, "15,000%")

    def test_rate_date_before_opening_is_rejected(self):
        with self.assertRaises(ValueError):
            set_savings_rate(self.savings, Decimal("5"), date(2025, 12, 1))

    def test_savings_account_visible_on_dashboard_and_accounts_list(self):
        response = self.client.get(reverse("finance_accounts:list"))
        self.assertContains(response, "Накопительный счёт")
        self.assertContains(
            response, reverse("finance_accounts:savings_list")
        )
        self.assertNotContains(
            response,
            reverse("finance_accounts:savings_detail", args=[self.account.pk]),
        )
        dashboard = self.client.get(reverse("dashboard"))
        self.assertContains(dashboard, self.account.display_name)

    def test_savings_list_has_open_button_and_create_link(self):
        response = self.client.get(reverse("finance_accounts:savings_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.account.display_name)
        self.assertContains(
            response,
            reverse("finance_accounts:savings_detail", args=[self.account.pk]),
        )
        self.assertContains(response, "Открыть")
        self.assertContains(
            response, reverse("finance_accounts:savings_create")
        )

    def test_savings_list_is_private(self):
        other = User.objects.create_user("other-sav-list", password="pass12345")
        self.client.force_login(other)
        response = self.client.get(reverse("finance_accounts:savings_list"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, self.account.display_name)

    def test_savings_detail_shows_comment(self):
        response = self.client.get(
            reverse("finance_accounts:savings_detail", args=[self.account.pk])
        )
        self.assertContains(response, "Комментарий")
        self.assertContains(response, "Для отпуска")

    def test_long_comment_wraps_without_breaking_layout(self):
        long_comment = "я" * 128
        self.account.comment = long_comment
        self.account.save(update_fields=["comment"])
        detail = self.client.get(
            reverse("finance_accounts:savings_detail", args=[self.account.pk])
        )
        self.assertContains(detail, long_comment)
        self.assertContains(detail, "text-wrap-anywhere")
        accounts = self.client.get(reverse("finance_accounts:list"))
        self.assertContains(accounts, long_comment)
        self.assertContains(accounts, "comment-cell text-wrap-anywhere")

    def test_dashboard_shows_savings_block_sorted_by_next_payout(self):
        earlier = Account.objects.create(
            user=self.user,
            name="Накопительный ближайший",
            type=Account.Type.SAVINGS,
            bank=self.bank,
            number="5555",
            opened_at=date(2025, 12, 20),
            initial_balance=Decimal("100.00"),
        )
        SavingsAccount.objects.create(
            account=earlier,
            payout_day=SavingsAccount.PayoutDay.OPENING,
            interest_method=SavingsAccount.InterestMethod.DAILY,
        ).rates.create(rate=Decimal("10"), effective_date=date(2025, 12, 20))
        closed = Account.objects.create(
            user=self.user,
            name="Накопительный закрытый",
            type=Account.Type.SAVINGS,
            bank=self.bank,
            number="6666",
            opened_at=date(2025, 12, 1),
            is_active=False,
        )
        SavingsAccount.objects.create(
            account=closed,
            payout_day=SavingsAccount.PayoutDay.OPENING,
            interest_method=SavingsAccount.InterestMethod.DAILY,
        ).rates.create(rate=Decimal("10"), effective_date=date(2025, 12, 1))

        response = self.client.get(reverse("dashboard"))
        content = response.content.decode()
        self.assertContains(response, "Ближайшие накопительные счета")
        self.assertContains(response, "Накопительный ближайший")
        self.assertNotContains(response, "Накопительный закрытый")
        self.assertLess(
            content.index("Ближайшие вклады"),
            content.index("Ближайшие накопительные счета"),
        )
        self.assertLess(
            content.index("Ближайшие накопительные счета"),
            content.index("Бюджеты на месяц"),
        )
        self.assertEqual(
            [account.display_name for account in response.context["savings_accounts"]],
            ["Копилка (1234)", "Накопительный ближайший (5555)"],
        )
        self.assertIn("выплата 20.01.2026", content)
        self.assertIn(
            reverse("finance_accounts:savings_detail", args=[earlier.pk]),
            content,
        )
        self.assertIn(reverse("finance_accounts:savings_list"), content)

    def test_dashboard_highlights_savings_payout_within_three_days(self):
        soon = Account.objects.create(
            user=self.user,
            name="А Скорый накопительный",
            type=Account.Type.SAVINGS,
            bank=self.bank,
            number="3333",
            opened_at=date(2025, 12, 14),
        )
        soon_savings = SavingsAccount.objects.create(
            account=soon,
            payout_day=SavingsAccount.PayoutDay.OPENING,
            interest_method=SavingsAccount.InterestMethod.DAILY,
        )
        soon_savings.rates.create(
            rate=Decimal("10"), effective_date=date(2025, 12, 14)
        )
        later = Account.objects.create(
            user=self.user,
            name="Б Поздний накопительный",
            type=Account.Type.SAVINGS,
            bank=self.bank,
            number="4444",
            opened_at=date(2025, 12, 14),
        )
        later_savings = SavingsAccount.objects.create(
            account=later,
            payout_day=SavingsAccount.PayoutDay.OPENING,
            interest_method=SavingsAccount.InterestMethod.DAILY,
        )
        later_savings.rates.create(
            rate=Decimal("10"), effective_date=date(2025, 12, 14)
        )
        today = date.today()

        def fake_next_payout(savings):
            if savings.account_id == soon.pk:
                return today + timedelta(days=2)
            if savings.account_id == later.pk:
                return today + timedelta(days=5)
            return today + timedelta(days=10)

        with patch(
            "config.views.savings_next_payout",
            side_effect=fake_next_payout,
        ):
            response = self.client.get(reverse("dashboard"))
        accounts = response.context["savings_accounts"]
        self.assertEqual(
            [account.pk for account in accounts[:2]], [soon.pk, later.pk]
        )
        self.assertTrue(accounts[0].is_soon)
        self.assertFalse(accounts[1].is_soon)
        content = response.content.decode()
        self.assertEqual(
            content.count('style="background-color: #ffdb8b;"'), 1
        )
        style_pos = content.index('style="background-color: #ffdb8b;"')
        soon_pos = content.index("А Скорый накопительный (3333)")
        later_pos = content.index("Б Поздний накопительный (4444)")
        self.assertLess(style_pos, soon_pos)
        self.assertLess(soon_pos, later_pos)

    def test_savings_pages_are_private(self):
        other = User.objects.create_user("other-sav", password="pass12345")
        self.client.force_login(other)
        response = self.client.get(
            reverse("finance_accounts:savings_detail", args=[self.account.pk])
        )
        self.assertEqual(response.status_code, 404)

    def test_month_end_period_first_payout(self):
        account = Account.objects.create(
            user=self.user,
            name="Месячный",
            type=Account.Type.SAVINGS,
            bank=self.bank,
            number="2222",
            opened_at=date(2025, 12, 14),
        )
        savings = SavingsAccount.objects.create(
            account=account,
            payout_day=SavingsAccount.PayoutDay.MONTH_END,
            interest_method=SavingsAccount.InterestMethod.DAILY,
        )
        savings.rates.create(rate=Decimal("10"), effective_date=date(2025, 12, 14))
        self.assertEqual(savings_next_payout(savings), date(2025, 12, 31))
        period = savings_current_period(savings, date(2025, 12, 31))
        self.assertEqual(period["period_start"], date(2025, 12, 14))
        self.assertEqual(period["period_end"], date(2025, 12, 31))
        self.assertEqual(last_day_of_month(2024, 2), date(2024, 2, 29))
