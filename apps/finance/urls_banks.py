from django.urls import path

from . import views

app_name = "finance_banks"

urlpatterns = [
    path("", views.bank_list, name="list"),
    path("new/", views.bank_create, name="create"),
    path("<int:pk>/edit/", views.bank_update, name="update"),
    path("<int:pk>/delete/", views.bank_delete, name="delete"),
]
