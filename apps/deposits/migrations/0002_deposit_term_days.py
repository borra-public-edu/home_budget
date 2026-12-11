from django.db import migrations, models


def forwards(apps, schema_editor):
    """Переносит срок из месяцев в дни по фактическим датам текущего срока."""
    Deposit = apps.get_model("deposits", "Deposit")
    DepositTerm = apps.get_model("deposits", "DepositTerm")

    for deposit in Deposit.objects.all():
        term = (
            DepositTerm.objects.filter(deposit_id=deposit.pk)
            .order_by("-start_date", "-id")
            .first()
        )
        if term is not None:
            term_days = (term.end_date - term.start_date).days
        else:
            # Нет сроков — переводим месяцы в дни по средней длине месяца.
            term_days = int(deposit.term_months * 365.25 / 12 + 0.5)

        deposit.term_days = max(1, term_days)
        deposit.save(update_fields=["term_days"])


def backwards(apps, schema_editor):
    """Обратный перенос: дни в целые месяцы."""
    Deposit = apps.get_model("deposits", "Deposit")

    for deposit in Deposit.objects.all():
        months = int(deposit.term_days * 12 / 365.25 + 0.5)
        deposit.term_months = max(1, months)
        deposit.save(update_fields=["term_months"])


class Migration(migrations.Migration):

    dependencies = [
        ("deposits", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="deposit",
            name="term_days",
            field=models.PositiveIntegerField(
                default=365,
                help_text="Срок хранится в днях; на форме задаётся датой закрытия вклада.",
                verbose_name="Срок, дней",
            ),
        ),
        migrations.RunPython(forwards, backwards),
        migrations.RemoveField(
            model_name="deposit",
            name="term_months",
        ),
    ]
