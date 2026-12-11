import django.db.models.deletion
from django.db import migrations, models


def forwards(apps, schema_editor):
    """Переносит названия банков из вкладов в справочник."""
    Deposit = apps.get_model("deposits", "Deposit")
    Bank = apps.get_model("finance", "Bank")

    for deposit in Deposit.objects.all().iterator():
        name = (deposit.bank or "").strip() or "Без названия"
        bank, _ = Bank.objects.get_or_create(user_id=deposit.user_id, name=name)
        deposit.bank_ref_id = bank.pk
        deposit.save(update_fields=["bank_ref"])


def backwards(apps, schema_editor):
    """Возвращает названия банков в текстовое поле вклада."""
    Deposit = apps.get_model("deposits", "Deposit")

    for deposit in Deposit.objects.select_related("bank_ref").iterator():
        if deposit.bank_ref_id:
            deposit.bank = deposit.bank_ref.name
            deposit.save(update_fields=["bank"])


class Migration(migrations.Migration):

    dependencies = [
        ("deposits", "0002_deposit_term_days"),
        ("finance", "0002_bank_and_account_names"),
    ]

    operations = [
        migrations.AlterField(
            model_name="deposit",
            name="bank",
            field=models.CharField(max_length=100, null=True, verbose_name="Банк"),
        ),
        migrations.AddField(
            model_name="deposit",
            name="bank_ref",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="deposits",
                to="finance.bank",
                verbose_name="Банк",
            ),
        ),
        migrations.RunPython(forwards, backwards),
        migrations.RemoveField(
            model_name="deposit",
            name="bank",
        ),
        migrations.RenameField(
            model_name="deposit",
            old_name="bank_ref",
            new_name="bank",
        ),
        migrations.AlterField(
            model_name="deposit",
            name="bank",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="deposits",
                to="finance.bank",
                verbose_name="Банк",
            ),
        ),
    ]
