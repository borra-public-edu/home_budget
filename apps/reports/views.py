"""Отчёты за период."""
from datetime import date, datetime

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
        {"data": report_data(request.user, start, end)},
    )
