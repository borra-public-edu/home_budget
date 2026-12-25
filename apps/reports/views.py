"""Отчёты за период."""
from datetime import date, datetime, timedelta

from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from apps.finance.services import month_bounds

from .services import report_data


def _parse_date(value: str | None, default: date) -> date:
    if value:
        try:
            return datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError:
            pass
    return default


def _period_links(today: date) -> list[dict]:
    """Быстрые ссылки на популярные периоды отчёта."""
    current_start, current_end = month_bounds(today)
    previous_day = today.replace(day=1) - timedelta(days=1)
    previous_start, previous_end = month_bounds(previous_day)
    return [
        {
            "label": "Текущий месяц",
            "start": current_start,
            "end": current_end,
        },
        {
            "label": "Предыдущий месяц",
            "start": previous_start,
            "end": previous_end,
        },
        {
            "label": "Текущий год",
            "start": date(today.year, 1, 1),
            "end": date(today.year, 12, 31),
        },
        {
            "label": "Предыдущий год",
            "start": date(today.year - 1, 1, 1),
            "end": date(today.year - 1, 12, 31),
        },
    ]


@login_required
def report(request):
    today = date.today()
    default_start, default_end = month_bounds(today)
    start = _parse_date(request.GET.get("date_from"), default_start)
    end = _parse_date(request.GET.get("date_to"), default_end)
    if end < start:
        start, end = end, start
    return render(
        request,
        "reports/report.html",
        {
            "data": report_data(request.user, start, end),
            "period_links": _period_links(today),
        },
    )
