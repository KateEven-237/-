from django.urls import path

from . import views

urlpatterns = [
    path("", views.control_page, name="device_control"),
    path("api/command/", views.command_api, name="device_command"),
    path("api/status/", views.status_api, name="device_status"),
]
