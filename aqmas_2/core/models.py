from django.conf import settings
from django.db import models


class BaseModel(models.Model):
    """
    Abstract base model inherited by all AQMAS models.
    Provides audit fields: name, order, created, updated, created_by, updated_by.
    """

    name = models.CharField(
        max_length=255,
        null=True,
        blank=True,
        verbose_name="الاسم (Name)",
        help_text="الاسم أو المسمى",
    )

    order = models.PositiveIntegerField(
        default=0,
        blank=True,
        null=True,
        verbose_name="الترتيب (Order)",
        help_text="اتركه فارغاً ليتحدد تلقائياً بالتسلسل",
    )

    created = models.DateTimeField(
        auto_now_add=True,
        verbose_name="تاريخ الإنشاء",
        null=True,
    )

    updated = models.DateTimeField(
        auto_now=True,
        verbose_name="تاريخ آخر تعديل",
        null=True,
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="%(app_label)s_%(class)s_created",
        verbose_name="أُنشئ بواسطة",
    )

    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="%(app_label)s_%(class)s_updated",
        verbose_name="عُدِّل بواسطة",
    )

    class Meta:
        abstract = True
        ordering = ["order"]

    def save(self, *args, **kwargs):
        # التعبئة التلقائية لحقل الترتيب order إذا تُرك 0 أو فارغاً
        if self.order == 0 or self.order is None:
            max_order = self.__class__.objects.aggregate(models.Max("order"))["order__max"]
            self.order = (max_order or 0) + 1
        super().save(*args, **kwargs)

