# Django 3.1 需要显式声明 AppConfig，才能让 apps.ready() 里的自动采集生效。
default_app_config = "myApp.apps.MyappConfig"
