from django.urls import path

from . import views

app_name = "finance_accounts"

urlpatterns = [
    path("", views.account_list, name="list"),
    path("new/", views.account_create, name="create"),
    path("<int:pk>/edit/", views.account_update, name="update"),
    path("<int:pk>/history/", views.account_history, name="history"),
    path("<int:pk>/delete/", views.account_delete, name="delete"),
    path("savings/", views.savings_list, name="savings_list"),
    path("savings/new/", views.savings_create, name="savings_create"),
    path(
        "savings/<int:pk>/",
        views.savings_detail,
        name="savings_detail",
    ),
    path(
        "savings/<int:pk>/rate/",
        views.savings_rate_set,
        name="savings_rate",
    ),
    path(
        "savings/<int:pk>/payout/",
        views.savings_payout,
        name="savings_payout",
    ),
]
