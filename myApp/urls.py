from django.contrib import admin
from django.urls import path,include
from myApp import views


urlpatterns = [
    path("home/",views.home,name='home'),
    path("table/", views.table, name='table'),
    path("getdata/", views.getdata, name='getdata'),
    path("editPassword/", views.editPassword, name='editPassword'),
    path("proChart/", views.proChart, name='proChart'),
    path("comChart/", views.comChart, name='comChart'),
    path("mapChart/", views.mapChart, name='mapChart'),
    path("actChart/", views.actChart, name='actChart'),
    path("dashboard/", views.dashboard, name='dashboard'),
    path("predict/", views.predict, name='predict'),
    path("wordCloud/", views.wordCloud, name='wordCloud'),
    path("wordCloud/api/", views.wordcloud_api, name='wordcloud_api'),
    path("detail/<int:id>", views.detail, name='detail'),
    path("login/", views.login, name='login'),
    path("logOut/", views.logOut, name='logOut'),
    path("register/", views.register, name='register'),
    path('marketAnalysis/', views.market_analysis, name='market_analysis'),
    path('tianji/', views.tianji, name='tianji'),
    path('api/tianji-data/', views.get_tianji_data, name='tianji_data'),
    path('api/soil-data/', views.soil_data_api, name='soil_data_api'),
    path('api/mqtt-start/', views.mqtt_start_api, name='mqtt_start_api'),
    path('api/chongqing-map/', views.chongqing_map_api, name='chongqing_map_api'),
    path('feature_intro/', views.feature_intro, name='feature_intro'),
    path('chat/', views.chat, name='chat'),
    path('api/predict/', views.predict_api, name='predict_api'),
    path('api/market-analysis/', views.market_analysis_api, name='market_analysis_api'),
]
