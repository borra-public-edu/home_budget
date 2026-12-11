import django.db.models.deletion
from django.db import migrations, models


def forwards(apps, schema_editor):
    """Переносит банк вклада на его счёт."""
    Deposit = apps.get_model("deposits", "Deposit")
    Account = apps.get_model("finance", "Account")

    for deposit in Deposit.objects.select_related("account").iterator():
        if not deposit.bank_id:
            continue
        Account.objects.filter(pk=deposit.account_id).update(bank_id=deposit.bank_id)


def backwards(apps, schema_editor):
    """Возвращает банк со счёта в карточку вклада."""
    Deposit = apps.get_model("deposits", "Deposit")

    for deposit in Deposit.objects.select_related("account").iterator():
        if not deposit.account.bank_id:
            continue
        deposit.bank_id = deposit.account.bank_id
        deposit.save(update_fields=["bank"])


class Migration(migrations.Migration):

    dependencies = [
        ("deposits", "0003_bank_foreign_key"),
        ("finance", "0003_account_bank_account_comment_account_number_and_more"),
    ]

    operations = [
        # Поле делается необязательным, чтобы миграцию можно было откатить:
        # при обратном применении банк восстанавливается из счёта.
        migrations.AlterField(
            model_name="deposit",
            name="bank",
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
    ]
