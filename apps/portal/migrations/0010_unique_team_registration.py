from django.db import migrations, models
from django.db.models import Count


def check_duplicates(apps, schema_editor):
    Registration = apps.get_model('portal', 'Registration')
    duplicates = list(
        Registration.objects.using(schema_editor.connection.alias)
        .values('tournament_id', 'team_id').annotate(count=Count('id')).filter(count__gt=1)[:10]
    )
    if duplicates:
        raise RuntimeError(
            '存在同赛事同球队的重复报名，请先人工确认保留件并处理重复件后重试迁移；'
            f'本迁移不会自动删除报名或审核资料。示例：{duplicates}'
        )


class Migration(migrations.Migration):
    dependencies = [('portal', '0009_tournamentphoto')]
    operations = [
        migrations.RunPython(check_duplicates, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='registration',
            constraint=models.UniqueConstraint(
                fields=('tournament', 'team'), name='unique_tournament_team_registration',
            ),
        ),
    ]
