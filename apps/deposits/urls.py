from django.urls import path

from . import views

app_name = "deposits"

urlpatterns = [
    path("", views.deposit_list, name="list"),
    path("new/", views.deposit_create, name="create"),
    path("analytics/", views.deposit_report, name="analytics"),
    path("<int:pk>/", views.deposit_detail, name="detail"),
    path("<int:pk>/prolong/", views.deposit_prolong, name="prolong"),
    path("<int:pk>/income/", views.deposit_income, name="income"),
    path("<int:pk>/close/", views.deposit_close, name="close"),
    path("<int:pk>/close-early/", views.deposit_close_early, name="close_early"),
]
