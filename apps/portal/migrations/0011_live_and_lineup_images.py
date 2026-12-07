from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('portal', '0010_unique_team_registration')]
    operations = [
        migrations.AddField(
            model_name='matchevent', name='images',
            field=models.JSONField('播报图片', blank=True, default=list),
        ),
        migrations.AddField(
            model_name='bestlineup', name='image',
            field=models.CharField('阵容图片', blank=True, default='', max_length=500),
        ),
    ]
