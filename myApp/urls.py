from django.contrib import admin
from django.urls import path,include
from myApp import chat_views
from myApp import views, agri_pages
from myApp import realtime_views
from myApp import volume_views
from myApp import agent_views
from myApp import mascot_ai
from myApp import live_views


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

    # 知耘实时通话（MOSS-Live）
    path("live/", live_views.live_page, name='live_page'),
    path("api/live/grant/", live_views.live_grant, name='live_grant'),
    path("api/live/resume-grant/", live_views.live_resume_grant, name='live_resume_grant'),
    path("api/live/ws/", live_views.live_ws_ticket, name='live_ws_ticket'),
    path("api/live/camera/webrtc/", live_views.live_camera_webrtc, name='live_camera_webrtc'),
    path("api/live/control/", live_views.live_control, name='live_control'),
    path("api/live/agent/", live_views.live_agent, name='live_agent'),
    path("api/live/device-status/", live_views.live_device_status, name='live_device_status'),
    path("api/farm-profile-parse/", agri_pages.farm_profile_parse_api, name='farm_profile_parse_api'),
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
    path("api/camera/status/", realtime_views.camera_status, name='camera_status'),
    path("api/camera/ptz/", realtime_views.camera_ptz, name='camera_ptz'),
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
    path('api/market-detail/', agri_pages.market_detail_api, name='market_detail_api'),

    # 知耘 AI 会话接口
    path('api/conv/list/', chat_views.conv_list, name='conv_list'),
    path('api/conv/new/', chat_views.conv_new, name='conv_new'),
    path('api/conv/<int:cid>/messages/', chat_views.conv_messages, name='conv_messages'),
    path('api/conv/<int:cid>/send/', chat_views.conv_send, name='conv_send'),
    path('api/conv/<int:cid>/stream/', chat_views.conv_send_stream, name='conv_send_stream'),
    path('api/conv/<int:cid>/rename/', chat_views.conv_rename, name='conv_rename'),
    path('api/conv/<int:cid>/delete/', chat_views.conv_delete, name='conv_delete'),
    path('api/asr/', chat_views.asr, name='chat_asr'),
    path('api/tts/', chat_views.tts, name='chat_tts'),
]