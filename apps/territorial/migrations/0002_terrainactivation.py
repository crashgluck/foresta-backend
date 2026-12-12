from django.db import migrations, models


def initialize(apps, schema_editor):
    apps.get_model('territorial', 'TerrainActivation').objects.using(schema_editor.connection.alias).get_or_create(pk=1)


class Migration(migrations.Migration):
    dependencies = [('territorial', '0001_initial')]
    operations = [
        migrations.CreateModel(name='TerrainActivation', fields=[('id', models.PositiveSmallIntegerField(default=1, primary_key=True, serialize=False))]),
        migrations.RunPython(initialize, migrations.RunPython.noop),
    ]
