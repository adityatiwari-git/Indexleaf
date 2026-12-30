# Additive migration adding the Review model for Indexleaf review workspaces.
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('backend', '0002_private_documents'),
    ]

    operations = [
        migrations.CreateModel(
            name='Review',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('key', models.CharField(max_length=60)),
                ('title', models.CharField(max_length=300)),
                ('is_example', models.BooleanField(default=False)),
                ('data', models.JSONField(default=dict)),
                ('revision', models.PositiveIntegerField(default=0)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('library', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='reviews', to='backend.library')),
            ],
            options={
                'constraints': [models.UniqueConstraint(fields=('library', 'key'), name='review_in_library')],
            },
        ),
    ]
