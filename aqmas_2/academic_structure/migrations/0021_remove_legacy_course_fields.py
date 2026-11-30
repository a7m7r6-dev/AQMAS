from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("academic_structure", "0020_migrate_course_classification_data"),
    ]

    operations = [
        migrations.RemoveField(
            model_name="course",
            name="approved_by",
        ),
        migrations.RemoveField(
            model_name="course",
            name="category_type_2",
        ),
        migrations.RemoveField(
            model_name="course",
            name="course_type_1",
        ),
        migrations.RemoveField(
            model_name="course",
            name="elective_group",
        ),
        migrations.RemoveField(
            model_name="course",
            name="is_elective",
        ),
        migrations.RemoveField(
            model_name="course",
            name="lab_hours",
        ),
        migrations.RemoveField(
            model_name="course",
            name="passing_score",
        ),
        migrations.RemoveField(
            model_name="course",
            name="prepared_by",
        ),
        migrations.RemoveField(
            model_name="course",
            name="term_type_3",
        ),
    ]
