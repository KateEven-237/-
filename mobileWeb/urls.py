# -*- coding: utf-8 -*-
from django.urls import path

from . import views

app_name = "mobileWeb"

urlpatterns = [
    path("", views.home, name="home"),
    path("login/", views.login_view, name="login"),
    path("table/", views.table_view, name="table"),
    path("predict/", views.predict_view, name="predict"),
    path("market/", views.market_view, name="market"),
    path("realtime/", views.realtime_view, name="realtime"),
    path("more/", views.more_view, name="more"),
]
