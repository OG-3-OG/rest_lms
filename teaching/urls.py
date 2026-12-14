from django.urls import path

from . import views

app_name = "teaching"

urlpatterns = [
    path("", views.my_courses, name="my_courses"),
    path("attendance-flags/", views.attendance_flags, name="flags"),
    path("attendance-flags/<int:flag_id>/", views.review_flag, name="review_flag"),
    path("incompletes/", views.incompletes, name="incompletes"),
    path("grade/<int:registration_id>/", views.change_grade, name="change_grade"),
    path("file/<str:kind>/<int:item>/", views.download, name="download"),
    path("<int:pk>/", views.course_home, name="course"),
    path("<int:pk>/edit/", views.edit_page, name="edit_page"),
    path("<int:pk>/announcements/new/", views.announcement_new, name="announcement_new"),
    path("<int:pk>/announcements/<int:item>/delete/", views.announcement_delete, name="announcement_delete"),
    path("<int:pk>/materials/new/", views.material_edit, name="material_new"),
    path("<int:pk>/materials/<int:item>/", views.material_edit, name="material_edit"),
    path("<int:pk>/materials/<int:item>/delete/", views.material_delete, name="material_delete"),
    path("<int:pk>/assignments/new/", views.assignment_edit, name="assignment_new"),
    path("<int:pk>/assignments/<int:item>/", views.assignment_detail, name="assignment"),
    path("<int:pk>/assignments/<int:item>/edit/", views.assignment_edit, name="assignment_edit"),
    path("<int:pk>/assignments/<int:item>/delete/", views.assignment_delete, name="assignment_delete"),
    path("<int:pk>/categories/", views.categories, name="categories"),
    path("<int:pk>/gradebook/", views.gradebook, name="gradebook"),
    path("<int:pk>/final-grades/", views.final_grades, name="final_grades"),
    path("<int:pk>/attendance/", views.attendance, name="attendance"),
    path("<int:pk>/attendance/<int:session_id>/", views.take_attendance, name="take_attendance"),
]
