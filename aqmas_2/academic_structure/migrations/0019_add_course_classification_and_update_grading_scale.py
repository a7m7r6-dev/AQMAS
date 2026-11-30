from decimal import Decimal
import django.core.validators
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("academic_structure", "0018_academicprogram_passing_grade_programgradingscale"),
    ]

    operations = [
        migrations.AddField(
            model_name="course",
            name="course_type",
            field=models.CharField(
                choices=[("mandatory", "إجباري"), ("elective", "اختياري")],
                default="mandatory",
                max_length=20,
                verbose_name="نوع المقرر",
            ),
        ),
        migrations.AddField(
            model_name="course",
            name="course_source",
            field=models.CharField(
                choices=[
                    ("university", "جامعة"),
                    ("faculty", "كلية"),
                    ("department", "قسم"),
                    ("program", "برنامج"),
                ],
                default="program",
                max_length=20,
                verbose_name="مصدر المقرر",
            ),
        ),
        migrations.AddField(
            model_name="course",
            name="course_nature",
            field=models.CharField(
                choices=[
                    ("course", "مقرر"),
                    ("training", "تدريب"),
                    ("project", "مشروع"),
                ],
                default="course",
                max_length=20,
                verbose_name="طبيعة المقرر",
            ),
        ),
        migrations.AddField(
            model_name="course",
            name="elective_mode",
            field=models.CharField(
                choices=[
                    ("not_elective", "ليس اختياري"),
                    ("plan_slot", "اختياري يظهر في الخطة الدراسية"),
                    ("elective_option", "أحد خيارات المقرر الاختياري"),
                ],
                default="not_elective",
                max_length=25,
                verbose_name="وضع المقرر الاختياري",
            ),
        ),
        migrations.AddField(
            model_name="course",
            name="parent_elective_course",
            field=models.ForeignKey(
                blank=True,
                limit_choices_to={"elective_mode": "plan_slot"},
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="elective_options",
                to="academic_structure.course",
                verbose_name="المقرر الاختياري التابع له في الخطة",
            ),
        ),
        migrations.AlterField(
            model_name="course",
            name="credit_hours",
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                default=Decimal("0.00"),
                max_digits=5,
                validators=[django.core.validators.MinValueValidator(0)],
                verbose_name="الساعات المعتمدة",
            ),
        ),
        migrations.AlterField(
            model_name="course",
            name="order_in_domain",
            field=models.PositiveSmallIntegerField(
                default=1,
                help_text="الرقم التسلسلي للمقرر داخل هذا المجال المعرفي (1-99)",
                validators=[
                    django.core.validators.MinValueValidator(1),
                    django.core.validators.MaxValueValidator(99),
                ],
                verbose_name="الترتيب داخل المجال (Order)",
            ),
        ),
        migrations.RemoveConstraint(
            model_name="programgradingscale",
            name="unique_grading_symbol_per_program",
        ),
        migrations.RemoveField(
            model_name="programgradingscale",
            name="symbol",
        ),
        migrations.RemoveField(
            model_name="programgradingscale",
            name="gpa_points",
        ),
        migrations.AddConstraint(
            model_name="programgradingscale",
            constraint=models.UniqueConstraint(
                fields=("academic_program_id", "grade_ar"),
                name="unique_grading_grade_ar_per_program",
            ),
        ),
    ]
