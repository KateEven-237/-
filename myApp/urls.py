from django.contrib import admin
from django.urls import path,include
from myApp import views, agri_pages
from myApp import realtime_views
from myApp import volume_views
from myApp import agent_views
from myApp import mascot_ai


urlpatterns = [
    path("home/", agri_pages.home, name='home'),
    path("table/", views.table, name='table'),
    path("api/agent/overview/", agent_views.overview, name='agent_overview'),
    path("api/agent/quote/", agent_views.quote, name='agent_quote'),
    path("api/agent/volume/", agent_views.volume, name='agent_volume'),
    path("api/agent/forecast/", agent_views.forecast, name='agent_forecast'),
    path("api/agent/product/", agent_views.product_info, name='agent_product'),
    path("api/agent/search/", agent_views.search, name='agent_search'),
    path("api/mascot-chat/", mascot_ai.mascot_chat_api, name='mascot_chat_api'),
    path("volumeForecast/", volume_views.volume_forecast, name='volume_forecast'),
    path("api/volume-forecast/", volume_views.volume_forecast_api, name='volume_forecast_api'),
    path("editPassword/", views.editPassword, name='editPassword'),
    path("proChart/", views.proChart, name='proChart'),
    path("comChart/", views.comChart, name='comChart'),
    path("mapChart/", views.mapChart, name='mapChart'),
    path("actChart/", views.actChart, name='actChart'),
    path("dashboard/", views.dashboard, name='dashboard'),
    path("realtime/", realtime_views.realtime_page, name='realtime'),
    path("api/realtime/", realtime_views.realtime_api, name='realtime_api'),
    path("api/live/summary/", realtime_views.live_summary_api, name='live_summary_api'),
    path("predict/", agri_pages.sales_page, name='predict'),
    path("wordCloud/", agri_pages.wordcloud_page, name='wordCloud'),
    path("wordCloud/api/", views.wordcloud_api, name='wordcloud_api'),
    path("detail/<int:id>", views.detail, name='detail'),
    path("login/", views.login, name='login'),
    path("logOut/", views.logOut, name='logOut'),
    path("register/", views.register, name='register'),
    path('marketAnalysis/', agri_pages.market_page, name='market_analysis'),
    path('tianji/', views.tianji, name='tianji'),
    path('api/tianji-data/', views.get_tianji_data, name='tianji_data'),
    path('api/soil-data/', views.soil_data_api, name='soil_data_api'),
    path('api/cq-weather/', views.cq_weather_api, name='cq_weather_api'),
    path('api/mqtt-start/', views.mqtt_start_api, name='mqtt_start_api'),
    path('api/chongqing-map/', views.chongqing_map_api, name='chongqing_map_api'),
    path('chat/', views.chat, name='chat'),
    path('api/sales-forecast/', agri_pages.sales_api, name='sales_forecast_api'),
    path('api/market-forecast/', agri_pages.market_api, name='market_forecast_api'),
]
