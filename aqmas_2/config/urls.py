from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import path
from app2.views import print_program_specification

urlpatterns = [
    path('admin/', admin.site.urls),
    path('print-specification/', print_program_specification, name='print_specification_default'),
    path('print-specification/<int:spec_id>/', print_program_specification, name='print_program_specification'),
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATICFILES_DIRS[0])
