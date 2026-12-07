"""Disposable local browser fixture. Never opens the application's real database."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
from django.conf import settings

with tempfile.TemporaryDirectory(prefix='soccer-browser-') as temporary:
    settings.DATABASES['default']['NAME'] = str(Path(temporary) / 'test.sqlite3')
    settings.MEDIA_ROOT = str(Path(temporary) / 'media')
    import django
    django.setup()
    from django.core.management import call_command
    from apps.portal.tests import BugRegressionTests
    from apps.portal.models import Match, Registration, Tournament, SelectionBest
    from apps.accounts.models import User
    from apps.common.models import SystemConfig
    from django.utils import timezone
    from datetime import timedelta
    call_command('migrate', verbosity=0)
    BugRegressionTests.setUpTestData()
    creator = User.objects.create_user(username='creator', role='school')
    for user in (BugRegressionTests.admin, BugRegressionTests.city, BugRegressionTests.school_admin, BugRegressionTests.owner, creator):
        user.set_password('browser-test-only-123')
        user.save()
    f = BugRegressionTests
    f.player.status = 'active'; f.player.save()
    coach = f.team.coaches.get(); coach.status = 'active'; coach.save()
    SystemConfig.objects.create(key='publicity_enabled', value='true')
    Registration.objects.create(team=f.away, tournament=f.tournament, team_name='其他球队公示', group_type='primary', status='approved', player_count=1)
    SelectionBest.objects.create(player=f.player, group_type='primary', status='publicized', total=99)
    Tournament.objects.create(name='已截止测试赛事', status='signing', sign_start_at=timezone.now()-timedelta(days=3), sign_end_at=timezone.now()-timedelta(days=1))
    Match.objects.create(home_team=BugRegressionTests.away, away_team=BugRegressionTests.team,
                         group_type='primary', round_name='第二场', match_time=timezone.now()-timedelta(hours=2))
    print('Disposable fixture ready on 127.0.0.1:18000', flush=True)
    call_command('runserver', '127.0.0.1:18000', use_reloader=False)
