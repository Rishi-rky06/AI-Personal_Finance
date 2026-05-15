# project/urls.py
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('tracker.urls')),
    path('accounts/', include('allauth.urls')),  # for Google OAuth
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)