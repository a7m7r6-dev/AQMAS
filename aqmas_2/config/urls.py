from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from app1.views import print_app1_program
from app2.views import print_program_specification

urlpatterns = [
    path('admin/', admin.site.urls),
    # APP1 Print URLs (Academic Program & Outcomes alone)
    path('app1/', include('app1.urls')),
    path('print-program/', print_app1_program, name='print_app1_program_default'),
    path('print-program/<int:program_id>/', print_app1_program, name='print_app1_program'),
    # APP2 Print URLs (CAQA Program Specification)
    path('print-specification/', print_program_specification, name='print_specification_default'),
    path('print-specification/<int:spec_id>/', print_program_specification, name='print_program_specification'),
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATICFILES_DIRS[0])
