from django.urls import path
from .views import print_app1_program

urlpatterns = [
    path('print-program/', print_app1_program, name='print_app1_program_default'),
    path('print-program/<int:program_id>/', print_app1_program, name='print_app1_program'),
]

