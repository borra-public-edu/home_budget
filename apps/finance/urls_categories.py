from django.urls import path

from . import views

app_name = "finance_categories"

urlpatterns = [
    path("", views.category_list, name="list"),
    path("new/", views.category_create, name="create"),
    path("<int:pk>/edit/", views.category_update, name="update"),
    path("<int:pk>/archive/", views.category_archive, name="archive"),
    path("subcategories/", views.subcategory_list, name="subcategory_list"),
    path(
        "subcategories/new/",
        views.subcategory_create,
        name="subcategory_create",
    ),
    path(
        "subcategories/<int:pk>/edit/",
        views.subcategory_update,
        name="subcategory_update",
    ),
    path(
        "subcategories/<int:pk>/delete/",
        views.subcategory_delete,
        name="subcategory_delete",
    ),
]
