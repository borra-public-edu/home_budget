from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from apps.finance.models import Account, Bank, Category, Transaction, Transfer

from .forms import DepositCloseForm, DepositCreateForm, DepositProlongForm
from .models import Deposit, DepositTerm, days_to_months
from .services import (
    INTEREST_CATEGORY,
    TERM_NOT_FINISHED_ERROR,
    accrue_interest,
    close_deposit,
    default_early_income,
    deposit_analytics,
    deposit_closure_charts,
    interest_amount,
    prolong_deposit,
    set_accrued_interest,
)


class DepositServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("carol", password="pass12345")
        self.bank = Bank.objects.create(user=self.user, name="Банк")
        self.account = Account.objects.create(
            user=self.user,
            name="Вклад",
            type=Account.Type.DEPOSIT,
            bank=self.bank,
            number="1234",
            initial_balance=Decimal("100000.00"),
        )
        self.target = Account.objects.create(user=self.user, name="Карта")
        self.deposit = Deposit.objects.create(
            user=self.user, account=self.account, term_days=366
        )
        self.term = DepositTerm.objects.create(
            deposit=self.deposit,
            start_date=date(2024, 1, 1),
            end_date=date(2025, 1, 1),
            interest_rate=Decimal("10.000"),
        )

    def test_days_to_months_rounds_to_whole_months(self):
        self.assertEqual(days_to_months(28), 1)
        self.assertEqual(days_to_months(31), 1)
        self.assertEqual(days_to_months(32), 1)
        self.assertEqual(days_to_months(61), 2)
        self.assertEqual(days_to_months(365), 12)
        self.assertEqual(days_to_months(366), 12)

    def test_interest_amount(self):
        self.assertEqual(
            interest_amount(Decimal("100000.00"), Decimal("10"), 366),
            Decimal("10027.40"),
        )

    def test_interest_comment_uses_deposit_name_and_number(self):
        accrue_interest(self.deposit)

        transaction = Transaction.objects.get(account=self.account)
        self.assertEqual(
            transaction.comment, "Проценты по вкладу «Вклад (1234)»"
        )

    def test_edit_updates_legacy_interest_comment(self):
        category = Category.objects.create(
            user=self.user,
            name=INTEREST_CATEGORY,
            kind=Category.Kind.INCOME,
        )
        legacy = Transaction.objects.create(
            user=self.user,
            account=self.account,
            category=category,
            kind=Category.Kind.INCOME,
            amount=Decimal("100.00"),
            date=self.term.end_date,
            comment=f"Проценты по вкладу «{self.bank}»",
        )

        set_accrued_interest(self.deposit, Decimal("200.00"))

        legacy.refresh_from_db()
        self.assertEqual(legacy.amount, Decimal("200.00"))
        self.assertEqual(
            legacy.comment, "Проценты по вкладу «Вклад (1234)»"
        )
        self.assertEqual(Transaction.objects.count(), 1)

    def test_set_accrued_interest_creates_income(self):
        amount = set_accrued_interest(self.deposit, Decimal("500.00"))

        self.assertEqual(amount, Decimal("500.00"))
        self.term.refresh_from_db()
        self.assertEqual(self.term.accrued_interest, Decimal("500.00"))
        self.assertEqual(self.account.balance, Decimal("100500.00"))
        self.assertEqual(
            Transaction.objects.get(account=self.account).amount,
            Decimal("500.00"),
        )

    def test_set_accrued_interest_updates_existing_income(self):
        accrue_interest(self.deposit)

        set_accrued_interest(self.deposit, Decimal("9000.00"))

        self.assertEqual(Transaction.objects.count(), 1)
        self.assertEqual(
            Transaction.objects.get(account=self.account).amount,
            Decimal("9000.00"),
        )
        self.assertEqual(self.account.balance, Decimal("109000.00"))
        self.term.refresh_from_db()
        self.assertEqual(self.term.accrued_interest, Decimal("9000.00"))

    def test_set_accrued_interest_zero_removes_income(self):
        accrue_interest(self.deposit)

        set_accrued_interest(self.deposit, Decimal("0"))

        self.assertFalse(Transaction.objects.exists())
        self.assertEqual(self.account.balance, Decimal("100000.00"))
        self.term.refresh_from_db()
        self.assertEqual(self.term.accrued_interest, Decimal("0.00"))
        self.assertTrue(self.term.income_edited)

    def test_zero_income_is_not_recalculated_on_close(self):
        set_accrued_interest(self.deposit, Decimal("0"))

        interest = close_deposit(self.deposit, target_account=self.target)

        self.assertEqual(interest, Decimal("0.00"))
        self.assertFalse(Transaction.objects.exists())
        self.assertEqual(self.target.balance, Decimal("100000.00"))

    def test_prolongation_credits_interest_and_keeps_term(self):
        new_term, accrued = prolong_deposit(self.deposit, Decimal("8"))

        self.assertEqual(accrued, Decimal("10027.40"))
        self.assertEqual(self.account.balance, Decimal("110027.40"))
        self.assertTrue(
            Transaction.objects.filter(
                account=self.account,
                kind=Category.Kind.INCOME,
                amount=Decimal("10027.40"),
            ).exists()
        )
        self.assertEqual(new_term.start_date, date(2025, 1, 1))
        self.assertEqual(new_term.end_date, date(2026, 1, 2))
        self.assertEqual((new_term.end_date - new_term.start_date).days, 366)
        self.assertEqual(new_term.interest_rate, Decimal("8.000"))
        self.assertEqual(self.deposit.terms.count(), 2)

    def test_prolongation_with_custom_end_date(self):
        new_term, accrued = prolong_deposit(
            self.deposit, Decimal("8"), date(2025, 7, 1)
        )

        self.assertEqual(accrued, Decimal("10027.40"))
        self.assertEqual(new_term.start_date, date(2025, 1, 1))
        self.assertEqual(new_term.end_date, date(2025, 7, 1))
        self.assertEqual((new_term.end_date - new_term.start_date).days, 181)
        self.assertEqual(new_term.interest_rate, Decimal("8.000"))
        self.deposit.refresh_from_db()
        self.assertEqual(self.deposit.term_days, 181)

    def test_prolongation_rejects_end_date_before_current_end(self):
        with self.assertRaises(ValueError):
            prolong_deposit(self.deposit, Decimal("8"), date(2025, 1, 1))

        self.assertEqual(self.deposit.terms.count(), 1)
        self.assertFalse(Transaction.objects.exists())

    def _create_future_deposit(self):
        account = Account.objects.create(
            user=self.user,
            name="Будущий вклад",
            type=Account.Type.DEPOSIT,
            bank=self.bank,
            number="9999",
            initial_balance=Decimal("1000.00"),
        )
        deposit = Deposit.objects.create(
            user=self.user, account=account, term_days=30
        )
        DepositTerm.objects.create(
            deposit=deposit,
            start_date=date.today(),
            end_date=date.today() + timedelta(days=30),
            interest_rate=Decimal("10"),
        )
        return deposit

    def test_prolongation_rejected_before_term_end(self):
        deposit = self._create_future_deposit()

        with self.assertRaisesMessage(ValueError, TERM_NOT_FINISHED_ERROR):
            prolong_deposit(deposit, Decimal("8"))

        self.assertEqual(deposit.terms.count(), 1)
        self.assertFalse(Transaction.objects.exists())

    def test_close_at_maturity_rejected_before_term_end(self):
        deposit = self._create_future_deposit()

        with self.assertRaisesMessage(ValueError, TERM_NOT_FINISHED_ERROR):
            close_deposit(deposit, target_account=self.target)

        deposit.refresh_from_db()
        self.assertEqual(deposit.status, Deposit.Status.ACTIVE)
        self.assertFalse(Transfer.objects.exists())
        self.assertFalse(Transaction.objects.exists())

    def test_early_close_allowed_before_term_end(self):
        deposit = self._create_future_deposit()

        interest = close_deposit(
            deposit,
            target_account=self.target,
            early=True,
            income=Decimal("0"),
        )

        deposit.refresh_from_db()
        self.assertEqual(interest, Decimal("0.00"))
        self.assertEqual(deposit.status, Deposit.Status.CLOSED_EARLY)

    def test_default_early_income_uses_elapsed_days(self):
        self.assertEqual(
            default_early_income(Decimal("100000.00"), 1), Decimal("0.03")
        )
        self.assertEqual(
            default_early_income(Decimal("100000.00"), 30), Decimal("0.82")
        )
        self.assertEqual(
            default_early_income(Decimal("100000.00"), 0), Decimal("0.00")
        )

    def test_early_close_default_income(self):
        interest = close_deposit(
            self.deposit,
            target_account=self.target,
            early=True,
            close_date=date(2024, 1, 2),
        )

        self.assertEqual(interest, Decimal("0.03"))
        self.assertEqual(Transaction.objects.count(), 1)
        self.deposit.refresh_from_db()
        self.assertEqual(self.deposit.status, Deposit.Status.CLOSED_EARLY)
        self.assertEqual(self.target.balance, Decimal("100000.03"))
        self.assertFalse(self.account.is_active)
        self.assertTrue(self.deposit.current_term.closed_early)
        self.assertEqual(
            self.deposit.current_term.accrued_interest, Decimal("0.03")
        )

    def test_early_close_default_income_after_30_days(self):
        interest = close_deposit(
            self.deposit,
            target_account=self.target,
            early=True,
            close_date=date(2024, 1, 31),
        )

        self.assertEqual(interest, Decimal("0.82"))
        self.assertEqual(self.target.balance, Decimal("100000.82"))

    def test_early_close_zero_income(self):
        interest = close_deposit(
            self.deposit,
            target_account=self.target,
            early=True,
            income=Decimal("0"),
        )

        self.assertEqual(interest, Decimal("0.00"))
        self.assertFalse(Transaction.objects.exists())
        self.assertEqual(self.target.balance, Decimal("100000.00"))

    def test_early_close_custom_income(self):
        interest = close_deposit(
            self.deposit,
            target_account=self.target,
            early=True,
            income=Decimal("500.00"),
        )

        self.assertEqual(interest, Decimal("500.00"))
        self.assertEqual(self.target.balance, Decimal("100500.00"))
        transaction = Transaction.objects.get(account=self.account)
        self.assertEqual(transaction.amount, Decimal("500.00"))
        self.assertEqual(
            transaction.comment, "Проценты по вкладу «Вклад (1234)»"
        )

    def test_full_close_credits_interest_and_returns_body(self):
        interest = close_deposit(self.deposit, target_account=self.target)

        self.assertEqual(interest, Decimal("10027.40"))
        self.assertEqual(self.target.balance, Decimal("110027.40"))
        self.deposit.refresh_from_db()
        self.assertEqual(self.deposit.status, Deposit.Status.CLOSED)
        self.assertEqual(self.deposit.closed_at, date(2025, 1, 1))
        transfer = Transfer.objects.get(to_account=self.target)
        self.assertEqual(
            transfer.comment, "Возврат вклада «Вклад (1234)»"
        )

    def test_analytics_closure_charts_use_fact_and_forecast(self):
        today = date.today()
        year = today.year

        # Закрытый в срок вклад: факт в январе текущего года.
        closed_account = Account.objects.create(
            user=self.user,
            name="Закрытый в срок",
            type=Account.Type.DEPOSIT,
            bank=self.bank,
            number="1111",
            initial_balance=Decimal("1000.00"),
        )
        closed_deposit = Deposit.objects.create(
            user=self.user, account=closed_account, term_days=31
        )
        DepositTerm.objects.create(
            deposit=closed_deposit,
            start_date=date(year - 1, 12, 1),
            end_date=date(year, 1, 1),
            interest_rate=Decimal("10"),
            start_balance=Decimal("1000.00"),
        )
        closed_interest = interest_amount(Decimal("1000.00"), Decimal("10"), 31)
        close_deposit(closed_deposit, target_account=self.target)

        # Досрочно закрытый вклад: факт в мае текущего года.
        early_account = Account.objects.create(
            user=self.user,
            name="Закрытый досрочно",
            type=Account.Type.DEPOSIT,
            bank=self.bank,
            number="2222",
            initial_balance=Decimal("2000.00"),
        )
        early_deposit = Deposit.objects.create(
            user=self.user, account=early_account, term_days=365
        )
        DepositTerm.objects.create(
            deposit=early_deposit,
            start_date=date(year, 1, 1),
            end_date=date(year + 1, 1, 1),
            interest_rate=Decimal("10"),
            start_balance=Decimal("2000.00"),
        )
        close_deposit(
            early_deposit,
            target_account=self.target,
            early=True,
            close_date=date(year, 5, 10),
            income=Decimal("50.00"),
        )

        # Активный вклад: прогноз закрытия в марте следующего года.
        active_account = Account.objects.create(
            user=self.user,
            name="Активный",
            type=Account.Type.DEPOSIT,
            bank=self.bank,
            number="3333",
            initial_balance=Decimal("5000.00"),
        )
        active_deposit = Deposit.objects.create(
            user=self.user, account=active_account, term_days=100
        )
        active_start = date(year, 1, 1)
        active_end = date(year + 1, 3, 15)
        active_days = (active_end - active_start).days
        DepositTerm.objects.create(
            deposit=active_deposit,
            start_date=active_start,
            end_date=active_end,
            interest_rate=Decimal("10"),
            start_balance=Decimal("5000.00"),
        )
        expected_interest = interest_amount(
            Decimal("5000.00"), Decimal("10"), active_days
        )

        charts = deposit_analytics(self.user)["closure_charts"]
        self.assertEqual([chart["year"] for chart in charts], [year, year + 1])
        current, next_year = charts
        self.assertEqual(len(current["labels"]), 12)
        self.assertEqual(len(current["total"]), 12)
        self.assertEqual(len(current["interest"]), 12)

        expected_closed_total = Decimal("1000.00") + closed_interest
        self.assertAlmostEqual(
            current["total"][0], float(expected_closed_total), places=2
        )
        self.assertAlmostEqual(
            current["interest"][0], float(closed_interest), places=2
        )
        self.assertAlmostEqual(current["total"][4], 2050.00, places=2)
        self.assertAlmostEqual(current["interest"][4], 50.00, places=2)
        self.assertAlmostEqual(
            next_year["total"][2],
            float(Decimal("5000.00") + expected_interest),
            places=2,
        )
        self.assertAlmostEqual(
            next_year["interest"][2], float(expected_interest), places=2
        )
        self.assertEqual(sum(current["total"]), float(expected_closed_total + Decimal("2050.00")))

    def test_analytics_closure_charts_assign_interest_by_accrual_month(self):
        year = date.today().year - 1
        account = Account.objects.create(
            user=self.user,
            name="Пролонгированный",
            type=Account.Type.DEPOSIT,
            bank=self.bank,
            number="4444",
            initial_balance=Decimal("10000.00"),
        )
        deposit = Deposit.objects.create(
            user=self.user, account=account, term_days=31
        )
        DepositTerm.objects.create(
            deposit=deposit,
            start_date=date(year, 1, 1),
            end_date=date(year, 2, 1),
            interest_rate=Decimal("10"),
            start_balance=Decimal("10000.00"),
        )
        prolong_deposit(deposit, new_rate=Decimal("10"), new_end_date=date(year, 3, 1))
        prolong_deposit(deposit, new_rate=Decimal("10"), new_end_date=date(year, 4, 1))
        close_deposit(deposit, target_account=self.target)
        deposit.refresh_from_db()

        interests = [
            term.accrued_interest
            for term in deposit.terms.order_by("start_date", "id")
        ]
        self.assertEqual(
            interests,
            [Decimal("84.93"), Decimal("77.36"), Decimal("86.31")],
        )
        chart = deposit_closure_charts(
            self.user, today=date(year, 4, 1)
        )[0]
        self.assertAlmostEqual(chart["interest"][1], 84.93, places=2)
        self.assertAlmostEqual(chart["interest"][2], 77.36, places=2)
        self.assertAlmostEqual(chart["interest"][3], 86.31, places=2)
        self.assertAlmostEqual(chart["total"][1], 0.00, places=2)
        self.assertAlmostEqual(chart["total"][2], 0.00, places=2)
        self.assertAlmostEqual(chart["total"][3], 10248.60, places=2)

    def test_analytics_closure_charts_active_prolonged_interest_months(self):
        year = date.today().year - 1
        account = Account.objects.create(
            user=self.user,
            name="Активный пролонгированный",
            type=Account.Type.DEPOSIT,
            bank=self.bank,
            number="5555",
            initial_balance=Decimal("10000.00"),
        )
        deposit = Deposit.objects.create(
            user=self.user, account=account, term_days=31
        )
        DepositTerm.objects.create(
            deposit=deposit,
            start_date=date(year, 1, 1),
            end_date=date(year, 2, 1),
            interest_rate=Decimal("10"),
            start_balance=Decimal("10000.00"),
        )
        prolong_deposit(deposit, new_rate=Decimal("10"), new_end_date=date(year, 3, 1))
        deposit.refresh_from_db()
        terms = list(deposit.terms.order_by("start_date", "id"))
        first_interest = terms[0].accrued_interest
        expected_current = interest_amount(
            account.balance, terms[1].interest_rate, terms[1].days
        )

        chart = deposit_closure_charts(
            self.user, today=date(year, 3, 1)
        )[0]
        self.assertAlmostEqual(
            chart["interest"][1], float(first_interest), places=2
        )
        self.assertAlmostEqual(
            chart["interest"][2], float(expected_current), places=2
        )
        self.assertAlmostEqual(chart["total"][1], 0.00, places=2)
        self.assertAlmostEqual(
            chart["total"][2],
            float(account.balance + expected_current),
            places=2,
        )

    def test_analytics_totals(self):
        second_bank = Bank.objects.create(user=self.user, name="Другой банк")
        second_account = Account.objects.create(
            user=self.user,
            name="Вклад 2",
            type=Account.Type.DEPOSIT,
            bank=second_bank,
            number="5678",
            initial_balance=Decimal("50000.00"),
        )
        second = Deposit.objects.create(
            user=self.user, account=second_account, term_days=182
        )
        DepositTerm.objects.create(
            deposit=second,
            start_date=date(2024, 2, 1),
            end_date=date(2024, 8, 1),
            interest_rate=Decimal("5"),
        )

        data = deposit_analytics(self.user)
        self.assertEqual(data["count"], 2)
        self.assertEqual(data["total"], Decimal("150000.00"))
        self.assertEqual(data["by_bank"][0][0], "Банк")
        self.assertEqual(data["by_bank"][1][0], "Другой банк")


class DepositViewTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("dave", password="pass12345")
        self.client.force_login(self.user)
        self.target_account = Account.objects.create(user=self.user, name="Карта")

    def _create_deposit(self, name, end_date):
        bank = Bank.objects.create(user=self.user, name=f"Банк {name}")
        account = Account.objects.create(
            user=self.user,
            name=name,
            type=Account.Type.DEPOSIT,
            bank=bank,
            number="1234",
            initial_balance=Decimal("1000.00"),
        )
        deposit = Deposit.objects.create(
            user=self.user,
            account=account,
            term_days=(end_date - date(2024, 1, 1)).days,
        )
        DepositTerm.objects.create(
            deposit=deposit,
            start_date=date(2024, 1, 1),
            end_date=end_date,
            interest_rate=Decimal("10"),
        )
        return deposit

    def test_list_is_sorted_by_end_date(self):
        late = self._create_deposit("Поздний", date(2026, 12, 1))
        early = self._create_deposit("Ранний", date(2026, 3, 1))
        response = self.client.get(reverse("deposits:list"))
        content = response.content.decode()
        self.assertLess(
            content.index(early.bank.name), content.index(late.bank.name)
        )

    def test_list_links_account_not_bank(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))
        response = self.client.get(reverse("deposits:list"))
        content = response.content.decode()
        account_url = reverse("finance_accounts:update", args=[deposit.account_id])
        self.assertIn(
            f'<a href="{account_url}">{deposit.account.display_name}</a>', content
        )
        self.assertNotIn(
            f'<a href="{reverse("deposits:detail", args=[deposit.pk])}">'
            f"{deposit.bank.name}</a>",
            content,
        )

    def test_list_has_history_link_for_each_deposit(self):
        first = self._create_deposit("Первый", date(2025, 1, 1))
        second = self._create_deposit("Второй", date(2025, 6, 1))

        response = self.client.get(reverse("deposits:list"))
        content = response.content.decode()

        for deposit in (first, second):
            history_url = reverse(
                "finance_accounts:history", args=[deposit.account_id]
            )
            self.assertIn(
                f'<a class="btn btn-sm btn-outline-primary" '
                f'href="{history_url}">История</a>',
                content,
            )

    def _assert_links_account_not_bank(self, url_name):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))
        response = self.client.get(reverse(url_name))
        content = response.content.decode()
        account_url = reverse("finance_accounts:update", args=[deposit.account_id])
        self.assertIn(
            f'<a href="{account_url}">{deposit.account.display_name}</a>', content
        )
        self.assertNotIn(
            f'<a href="{reverse("deposits:detail", args=[deposit.pk])}">'
            f"{deposit.bank.name}</a>",
            content,
        )

    def test_dashboard_links_deposit_detail_not_account(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))
        response = self.client.get(reverse("dashboard"))
        content = response.content.decode()
        detail_url = reverse("deposits:detail", args=[deposit.pk])
        self.assertIn(
            f'<a href="{detail_url}">{deposit.account.display_name}</a>', content
        )
        account_url = reverse("finance_accounts:update", args=[deposit.account_id])
        self.assertNotIn(
            f'<a href="{account_url}">{deposit.account.display_name}</a>', content
        )
        self.assertLess(
            content.index(f">{deposit.account.display_name}</a>"),
            content.index(f">{deposit.bank.name}</div>"),
        )

    def test_dashboard_shows_at_most_six_deposits(self):
        for index in range(7):
            self._create_deposit(f"Вклад {index}", date(2030, 1, index + 1))

        response = self.client.get(reverse("dashboard"))

        self.assertEqual(len(response.context["deposits"]), 6)

    def test_analytics_links_account_not_bank(self):
        self._assert_links_account_not_bank("deposits:analytics")

    def test_edit_income_view(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))

        response = self.client.post(
            reverse("deposits:income", args=[deposit.pk]),
            {"accrued_interest": "1234.56"},
        )

        self.assertRedirects(response, reverse("deposits:detail", args=[deposit.pk]))
        deposit.refresh_from_db()
        self.assertEqual(
            deposit.current_term.accrued_interest, Decimal("1234.56")
        )
        self.assertEqual(deposit.account.balance, Decimal("2234.56"))

    def test_detail_page_has_income_form(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))

        response = self.client.get(reverse("deposits:detail", args=[deposit.pk]))

        self.assertContains(
            response, reverse("deposits:income", args=[deposit.pk])
        )
        self.assertContains(response, "Доход по вкладу, ₽")

    def test_detail_terms_history_has_balance_and_no_note(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))
        term = deposit.current_term
        term.start_balance = Decimal("1000.00")
        term.save(update_fields=["start_balance"])

        response = self.client.get(reverse("deposits:detail", args=[deposit.pk]))

        content = response.content.decode()
        self.assertContains(response, "<th class=\"text-end\">Баланс</th>", html=True)
        self.assertContains(response, "1000,00")
        self.assertNotContains(response, "Примечание")
        self.assertNotContains(response, "досрочно</span>")

    def test_term_start_balance_is_saved_on_create_and_prolong(self):
        bank = Bank.objects.create(user=self.user, name="Сбер")
        response = self.client.post(
            reverse("deposits:create"),
            {
                "account_name": "Мой вклад",
                "bank": bank.pk,
                "account_number": "1234",
                "amount": "50000.00",
                "interest_rate": "10",
                "start_date": "2025-01-01",
                "end_date": "2026-01-01",
            },
        )
        self.assertEqual(response.status_code, 302)
        deposit = Deposit.objects.get(account__bank=bank)
        self.assertEqual(deposit.current_term.start_balance, Decimal("50000.00"))

        self.client.post(
            reverse("deposits:prolong", args=[deposit.pk]), {"new_rate": "9"}
        )
        deposit.refresh_from_db()
        new_term = deposit.current_term
        self.assertEqual(new_term.start_balance, Decimal("55000.00"))

    def test_edited_income_survives_prolongation(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))

        self.client.post(
            reverse("deposits:income", args=[deposit.pk]),
            {"accrued_interest": "777.00"},
        )
        self.client.post(
            reverse("deposits:prolong", args=[deposit.pk]), {"new_rate": "9"}
        )

        deposit.refresh_from_db()
        old_term = deposit.terms.order_by("start_date").first()
        self.assertEqual(old_term.accrued_interest, Decimal("777.00"))
        self.assertEqual(
            Transaction.objects.get(account=deposit.account).amount,
            Decimal("777.00"),
        )

    def test_income_form_accepts_comma_and_spaces(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))

        self.client.post(
            reverse("deposits:income", args=[deposit.pk]),
            {"accrued_interest": "1 234,56"},
        )

        deposit.refresh_from_db()
        self.assertEqual(
            deposit.current_term.accrued_interest, Decimal("1234.56")
        )

    def test_detail_and_prolong_show_manual_income(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))
        self.client.post(
            reverse("deposits:income", args=[deposit.pk]),
            {"accrued_interest": "777"},
        )

        detail = self.client.get(reverse("deposits:detail", args=[deposit.pk]))
        self.assertContains(detail, "изменён вручную")
        self.assertContains(detail, "777,00")

        prolong = self.client.get(reverse("deposits:prolong", args=[deposit.pk]))
        self.assertContains(prolong, "Доход к начислению")
        self.assertContains(prolong, "777,00")

    def test_income_form_shows_error_for_invalid_amount(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))

        response = self.client.post(
            reverse("deposits:income", args=[deposit.pk]),
            {"accrued_interest": "abc"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Доход не сохранён")
        self.assertEqual(Transaction.objects.count(), 0)

    def test_create_deposit_uses_only_own_banks(self):
        other = User.objects.create_user("erin", password="pass12345")
        foreign = Bank.objects.create(user=other, name="Чужой банк")
        response = self.client.post(
            reverse("deposits:create"),
            {
                "account_name": "Мой вклад",
                "bank": foreign.pk,
                "account_number": "1234",
                "amount": "100000.00",
                "interest_rate": "10.5",
                "start_date": "2026-01-01",
                "end_date": "2027-01-01",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Deposit.objects.exists())

    def test_bank_with_deposits_cannot_be_deleted(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))
        response = self.client.post(
            reverse("finance_banks:delete", args=[deposit.account.bank_id]), follow=True
        )
        self.assertTrue(Bank.objects.filter(pk=deposit.account.bank_id).exists())
        messages = [str(message) for message in response.context["messages"]]
        self.assertTrue(any("Нельзя удалить банк" in message for message in messages))

    def test_analytics_page_has_two_full_width_closure_charts(self):
        response = self.client.get(reverse("deposits:analytics"))
        content = response.content.decode()
        self.assertContains(response, "Закрытие вкладов —")
        self.assertContains(response, "closureChart")
        self.assertContains(response, "closure-charts-data")
        charts = response.context["data"]["closure_charts"]
        self.assertEqual(len(charts), 2)
        year = date.today().year
        self.assertContains(response, f'id="closureChart{year}"')
        self.assertContains(response, f'id="closureChart{year + 1}"')
        self.assertEqual(content.count("height: 380px"), 2)
        self.assertEqual(content.count("<th>Показатель</th>"), 2)
        self.assertEqual(content.count("<th>Тело + проценты</th>"), 2)
        self.assertEqual(content.count("<th>Проценты</th>"), 2)
        self.assertEqual(content.count("<th class=\"text-end\">Янв</th>"), 2)
        self.assertNotContains(response, "closureValueLabels")

    def test_create_prolong_and_close_pages(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))
        for url in [
            reverse("deposits:list"),
            reverse("deposits:detail", args=[deposit.pk]),
            reverse("deposits:prolong", args=[deposit.pk]),
            reverse("deposits:close", args=[deposit.pk]),
            reverse("deposits:close_early", args=[deposit.pk]),
            reverse("deposits:analytics"),
            reverse("deposits:create"),
        ]:
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_create_deposit_view(self):
        bank = Bank.objects.create(user=self.user, name="Сбер")
        response = self.client.post(
            reverse("deposits:create"),
            {
                "account_name": "Мой вклад",
                "bank": bank.pk,
                "account_number": "1234",
                "amount": "100000.00",
                "interest_rate": "10.5",
                "start_date": "2026-01-01",
                "end_date": "2027-01-01",
                "account_comment": "Зарплатный",
            },
        )
        deposit = Deposit.objects.get(account__bank__name="Сбер")
        self.assertRedirects(response, reverse("deposits:detail", args=[deposit.pk]))
        self.assertEqual(deposit.account.type, Account.Type.DEPOSIT)
        self.assertEqual(deposit.account.balance, Decimal("100000.00"))
        self.assertEqual(deposit.account.comment, "Зарплатный")
        self.assertEqual(deposit.account.opened_at, date(2026, 1, 1))
        self.assertEqual(deposit.term_days, 365)
        self.assertEqual(deposit.current_term.end_date, date(2027, 1, 1))

    def test_create_deposit_form_has_single_comment_last(self):
        form = DepositCreateForm(self.user)
        fields = list(form.fields)
        self.assertEqual(fields[-1], "account_comment")
        self.assertEqual(form.fields["account_comment"].label, "Комментарий")
        self.assertNotIn("comment", fields)
        self.assertNotIn("auto_renewal", fields)

    def test_create_deposit_requires_end_date_after_start(self):
        bank = Bank.objects.create(user=self.user, name="Сбер")
        response = self.client.post(
            reverse("deposits:create"),
            {
                "account_name": "Ошибочный вклад",
                "bank": bank.pk,
                "account_number": "1234",
                "amount": "100000.00",
                "interest_rate": "10.5",
                "start_date": "2026-01-01",
                "end_date": "2026-01-01",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Deposit.objects.filter(account__bank__name="Сбер").exists())
        self.assertContains(response, "Дата закрытия должна быть позже даты открытия.")

    def test_prolong_view_credits_interest(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))
        response = self.client.post(
            reverse("deposits:prolong", args=[deposit.pk]), {"new_rate": "8"}
        )
        self.assertRedirects(response, reverse("deposits:detail", args=[deposit.pk]))
        deposit.refresh_from_db()
        self.assertEqual(deposit.terms.count(), 2)
        self.assertTrue(
            Transaction.objects.filter(
                account=deposit.account, kind=Category.Kind.INCOME
            ).exists()
        )

    def test_prolong_form_defaults_to_same_days(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))

        form = DepositProlongForm(deposit=deposit)

        self.assertEqual(
            form.fields["new_end_date"].initial, date(2026, 1, 2)
        )

    def test_prolong_view_with_custom_end_date(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))

        response = self.client.post(
            reverse("deposits:prolong", args=[deposit.pk]),
            {"new_rate": "7", "new_end_date": "2025-07-01"},
        )

        self.assertRedirects(response, reverse("deposits:detail", args=[deposit.pk]))
        deposit.refresh_from_db()
        term = deposit.current_term
        self.assertEqual(term.end_date, date(2025, 7, 1))
        self.assertEqual(term.interest_rate, Decimal("7.000"))
        self.assertEqual(deposit.term_days, 181)

    def test_prolong_view_rejects_end_date_before_current_end(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))

        response = self.client.post(
            reverse("deposits:prolong", args=[deposit.pk]),
            {"new_rate": "7", "new_end_date": "2025-01-01"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            "Новая дата закрытия должна быть позже окончания текущего срока.",
        )
        self.assertEqual(deposit.terms.count(), 1)

    def test_prolong_view_rejects_before_term_end(self):
        deposit = self._create_deposit(
            "Будущий", date.today() + timedelta(days=30)
        )

        response = self.client.post(
            reverse("deposits:prolong", args=[deposit.pk]),
            {"new_rate": "8"},
            follow=True,
        )

        messages = [str(message) for message in response.context["messages"]]
        self.assertIn(TERM_NOT_FINISHED_ERROR, messages)
        self.assertContains(response, "alert-danger")
        self.assertEqual(deposit.terms.count(), 1)

    def test_close_view_rejects_before_term_end(self):
        deposit = self._create_deposit(
            "Будущий", date.today() + timedelta(days=30)
        )

        response = self.client.post(
            reverse("deposits:close", args=[deposit.pk]),
            {"target_account": self.target_account.pk},
            follow=True,
        )

        messages = [str(message) for message in response.context["messages"]]
        self.assertIn(TERM_NOT_FINISHED_ERROR, messages)
        deposit.refresh_from_db()
        self.assertEqual(deposit.status, Deposit.Status.ACTIVE)

    def test_early_close_view_allowed_before_term_end(self):
        deposit = self._create_deposit(
            "Будущий", date.today() + timedelta(days=30)
        )

        response = self.client.post(
            reverse("deposits:close_early", args=[deposit.pk]),
            {"target_account": self.target_account.pk, "income": "0"},
        )

        self.assertRedirects(
            response, reverse("deposits:detail", args=[deposit.pk])
        )
        deposit.refresh_from_db()
        self.assertEqual(deposit.status, Deposit.Status.CLOSED_EARLY)

    def test_close_early_form_defaults_to_income_for_elapsed_days(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))
        term = deposit.current_term
        days = (date.today() - term.start_date).days
        expected = default_early_income(deposit.account.balance, days)

        form = DepositCloseForm(deposit=deposit, early=True)

        self.assertEqual(form.fields["income"].initial, expected)
        self.assertGreater(expected, Decimal("0.00"))

    def test_close_early_page_shows_deposit_name_and_number(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))

        response = self.client.get(
            reverse("deposits:close_early", args=[deposit.pk])
        )

        self.assertContains(
            response, "Досрочное закрытие «Тест (1234)»"
        )
        self.assertContains(response, "0,01%")

    def test_close_early_view(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))
        response = self.client.post(
            reverse("deposits:close_early", args=[deposit.pk]),
            {"target_account": self.target_account.pk, "income": "0.01"},
        )
        self.assertRedirects(response, reverse("deposits:detail", args=[deposit.pk]))
        deposit.refresh_from_db()
        self.assertEqual(deposit.status, Deposit.Status.CLOSED_EARLY)
        self.assertEqual(Transaction.objects.count(), 1)
        self.assertEqual(self.target_account.balance, Decimal("1000.01"))

    def test_close_early_view_zero_income(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))
        response = self.client.post(
            reverse("deposits:close_early", args=[deposit.pk]),
            {"target_account": self.target_account.pk, "income": "0"},
        )
        self.assertRedirects(response, reverse("deposits:detail", args=[deposit.pk]))
        deposit.refresh_from_db()
        self.assertEqual(deposit.status, Deposit.Status.CLOSED_EARLY)
        self.assertFalse(Transaction.objects.exists())
        self.assertEqual(self.target_account.balance, Decimal("1000.00"))

    def test_close_early_view_custom_income(self):
        deposit = self._create_deposit("Тест", date(2025, 1, 1))
        response = self.client.post(
            reverse("deposits:close_early", args=[deposit.pk]),
            {"target_account": self.target_account.pk, "income": "250"},
        )
        self.assertRedirects(response, reverse("deposits:detail", args=[deposit.pk]))
        deposit.refresh_from_db()
        self.assertEqual(deposit.status, Deposit.Status.CLOSED_EARLY)
        self.assertEqual(self.target_account.balance, Decimal("1250.00"))
