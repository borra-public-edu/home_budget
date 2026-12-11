from django.contrib import admin
from django.urls import include, path

from .views import dashboard

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", dashboard, name="dashboard"),
    path("", include("apps.accounts.urls")),
    path("accounts/", include("apps.finance.urls_accounts")),
    path("banks/", include("apps.finance.urls_banks")),
    path("categories/", include("apps.finance.urls_categories")),
    path("operations/", include("apps.finance.urls_operations")),
    path("deposits/", include("apps.deposits.urls")),
    path("budgets/", include("apps.budgets.urls")),
    path("reports/", include("apps.reports.urls")),
]
