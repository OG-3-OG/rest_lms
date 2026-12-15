from django.urls import path

from . import views

app_name = "masters"

urlpatterns = [
    path("", views.master_list, name="list"),
    path("import/", views.import_syllabus, name="import"),
    path("copy-term/", views.copy_term, name="copy_term"),
    path("file/<str:kind>/<int:item>/", views.download, name="download"),
    path("section/<int:section_pk>/copy/", views.copy_into_section, name="copy_into_section"),
    path("<int:course_pk>/", views.master_detail, name="detail"),
    path("<int:course_pk>/edit/", views.master_edit, name="edit"),
    path("<int:course_pk>/copy-upcoming/", views.copy_upcoming, name="copy_upcoming"),
    path("<int:course_pk>/categories/", views.categories, name="categories"),
    path("<int:course_pk>/materials/new/", views.material_edit, name="material_new"),
    path("<int:course_pk>/materials/<int:item>/", views.material_edit, name="material_edit"),
    path("<int:course_pk>/materials/<int:item>/delete/", views.material_delete, name="material_delete"),
    path("<int:course_pk>/assignments/new/", views.assignment_edit, name="assignment_new"),
    path("<int:course_pk>/assignments/<int:item>/", views.assignment_edit, name="assignment_edit"),
    path("<int:course_pk>/assignments/<int:item>/delete/", views.assignment_delete, name="assignment_delete"),
]
