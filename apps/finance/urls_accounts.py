from django.urls import path

from . import views

app_name = "finance_accounts"

urlpatterns = [
    path("", views.account_list, name="list"),
    path("new/", views.account_create, name="create"),
    path("<int:pk>/edit/", views.account_update, name="update"),
    path("<int:pk>/history/", views.account_history, name="history"),
    path("<int:pk>/delete/", views.account_delete, name="delete"),
]
