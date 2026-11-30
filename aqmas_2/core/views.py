"""
مسارات النواة المشتركة (core):
تم توحيد واجهات النظام بالكامل عبر واجهات Django Admin القياسية.
"""

from django.shortcuts import redirect


def root_entry_view(request):
    """توجيه نقطة الدخول الرئيسية مباشرة إلى لوحة تحكم Django Admin."""
    return redirect("admin:index")
