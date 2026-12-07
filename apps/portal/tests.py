from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import User, AuditLog
from apps.common.models import School, Region
from .models import (Team, Player, Coach, Tournament, Registration, RegistrationPlayer,
                     Match, MatchResult, News, SelectionScore, SelectionBest)


def identity(serial=1, birthday='20100101'):
    base = f'110105{birthday}{serial:03d}'
    weights = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    return base + '10X98765432'[sum(int(n) * w for n, w in zip(base, weights)) % 11]


class BugRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_user(username='admin', role='admin')
        cls.owner = User.objects.create_user(username='owner', role='school')
        cls.city = User.objects.create_user(username='city', role='city', region_code='510100')
        Region.objects.create(code='510100', name='成都市')
        cls.school = School.objects.create(code='1234567890', name='测试小学', city_code='510100', stage='primary')
        cls.school_admin = User.objects.create_user(username='schooladmin', role='school_admin', school=cls.school)
        cls.team = Team.objects.create(name='测试队', school=cls.school, owner=cls.owner)
        cls.away = Team.objects.create(name='客队', school=cls.school)
        for serial, team in enumerate([cls.team, cls.away], 1):
            Player.objects.create(team=team, school=cls.school, name=f'球员{serial}', id_card=identity(serial), birth_date='2010-01-01')
            Coach.objects.create(team=team, name=f'教练{serial}', id_card=identity(serial+10, '19800101'))
        cls.player = cls.team.players.get()
        now = timezone.now()
        cls.tournament = Tournament.objects.create(name='赛事', status='signing',
            sign_start_at=now-timedelta(days=1), sign_end_at=now+timedelta(days=1))
        cls.match = Match.objects.create(home_team=cls.team, away_team=cls.away, group_type='primary',
            match_time=now-timedelta(hours=1), tournament=cls.tournament)

    def setUp(self):
        self.client = APIClient()
        self.client.force_authenticate(self.admin)

    def body(self, response):
        return response.json()['data']

    def registration_payload(self):
        return dict(team=self.team.pk, tournament=self.tournament.pk, group_type='primary', leader_name='领队')

    def test_duplicate_registration_rejected_without_duplicate_snapshots(self):
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.post('/api/registrations/', self.registration_payload(), format='json').status_code, 200)
        response = self.client.post('/api/registrations/', self.registration_payload(), format='json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Registration.objects.count(), 1)
        self.assertEqual(RegistrationPlayer.objects.count(), 1)

    def test_database_enforces_registration_uniqueness(self):
        Registration.objects.create(**self.registration_payload_for_model())
        with self.assertRaises(IntegrityError), transaction.atomic():
            Registration.objects.create(**self.registration_payload_for_model())

    def registration_payload_for_model(self):
        return dict(team=self.team, tournament=self.tournament, group_type='primary', leader_name='领队')

    def test_invalid_identity_and_birthday_rejected_on_partial_update(self):
        url = f'/api/portal/players/{self.player.pk}/'
        for payload in [{'id_card':'123'}, {'id_card':'110105194912310021'}, {'birth_date':'2011-01-01'}]:
            with self.subTest(payload=payload):
                self.assertEqual(self.client.patch(url, payload, format='json').status_code, 400)
        self.player.refresh_from_db()
        self.assertEqual(self.player.id_card, identity(1))

    def test_valid_identity_lowercase_x_normalized(self):
        response = self.client.patch(f'/api/portal/players/{self.player.pk}/',
            {'id_card':'11010519491231002x', 'birth_date':'1949-12-31'}, format='json')
        self.assertEqual(response.status_code, 200)
        self.player.refresh_from_db()
        self.assertEqual(self.player.id_card, '11010519491231002X')

    def test_coach_identity_validated(self):
        coach = self.team.coaches.get()
        self.assertEqual(self.client.patch(f'/api/portal/coaches/{coach.pk}/', {'id_card':'42'}, format='json').status_code, 400)

    def test_ended_signup_display_keeps_tournament_state(self):
        self.tournament.sign_end_at = timezone.now()-timedelta(hours=1)
        self.tournament.save()
        response = self.client.get(f'/api/portal/tournaments/{self.tournament.pk}/')
        data = self.body(response)
        self.assertEqual((data['status'], data['status_display'], data['registration_status']), ('signing','报名已截止','closed'))
        self.assertEqual(self.client.post('/api/registrations/', self.registration_payload(), format='json').status_code, 400)

    def test_future_signup_not_open(self):
        self.tournament.sign_start_at = timezone.now()+timedelta(days=1)
        self.tournament.sign_end_at = timezone.now()+timedelta(days=2)
        self.tournament.save()
        self.assertEqual(self.client.post('/api/registrations/', self.registration_payload(), format='json').status_code, 400)

    def test_future_tournament_cannot_be_finished(self):
        response = self.client.post('/api/portal/tournaments/', dict(name='未来赛事', status='finished',
            sign_start_at=str(timezone.now()+timedelta(days=1)), sign_end_at=str(timezone.now()+timedelta(days=2))), format='json')
        self.assertEqual(response.status_code, 400)

    def test_card_limits_create_and_patch(self):
        endpoint = '/api/portal/player-stats/'
        base = dict(match=self.match.pk, player=self.player.pk, minutes=45)
        for payload in [dict(yellow_cards=4), dict(red_cards=2), dict(yellow_cards=-1)]:
            self.assertEqual(self.client.post(endpoint, dict(base, **payload), format='json').status_code, 400)
        response = self.client.post(endpoint, dict(base, yellow_cards=3, red_cards=1), format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.client.patch(f'{endpoint}{self.body(response)["id"]}/', {'yellow_cards':99}, format='json').status_code, 400)

    def team_payload(self):
        return dict(name='新球队', school=self.school.pk,
            players=[dict(name='初始球员', id_card=identity(100), birth_date='2010-01-01')],
            coaches=[dict(name='初始教练', id_card=identity(100,'19800101'))])

    def test_team_creation_requires_initial_roster(self):
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.post('/api/portal/teams/', {'name':'空队'}, format='json').status_code, 400)
        payload = self.team_payload()
        response = self.client.post('/api/portal/teams/', payload, format='json')
        self.assertEqual(response.status_code, 201)
        team = Team.objects.get(pk=self.body(response)['id'])
        self.assertEqual((team.players.count(), team.coaches.count(), team.owner_id), (1,1,self.owner.pk))

    def test_invalid_initial_coach_does_not_create_team_or_players(self):
        payload = self.team_payload()
        payload['coaches'][0]['id_card'] = 'bad'
        count = (Team.objects.count(), Player.objects.count())
        self.assertEqual(self.client.post('/api/portal/teams/', payload, format='json').status_code, 400)
        self.assertEqual((Team.objects.count(), Player.objects.count()), count)

    def test_duplicate_initial_players_do_not_create_team(self):
        payload = self.team_payload()
        payload['players'] *= 2
        self.assertEqual(self.client.post('/api/portal/teams/', payload, format='json').status_code, 400)
        self.assertFalse(Team.objects.filter(name='新球队').exists())

    def test_last_player_or_coach_cannot_be_deleted_or_moved(self):
        self.assertEqual(self.client.delete(f'/api/portal/players/{self.player.pk}/').status_code, 400)
        coach = self.team.coaches.get()
        self.assertEqual(self.client.delete(f'/api/portal/coaches/{coach.pk}/').status_code, 400)
        self.assertEqual(self.client.patch(f'/api/portal/players/{self.player.pk}/', {'team':self.away.pk}, format='json').status_code, 400)

    def test_empty_team_cannot_create_match_or_publish_score(self):
        empty = Team.objects.create(name='历史空队', group_type='primary')
        response = self.client.post('/api/portal/matches/', dict(home_team=self.team.pk, away_team=empty.pk,
            group_type='primary', match_time=str(timezone.now())), format='json')
        self.assertEqual(response.status_code, 400)
        self.match.away_team = empty
        self.match.save()
        self.assertEqual(self.client.post('/api/portal/results/', dict(match=self.match.pk, home_score=1,away_score=0), format='json').status_code, 400)
        draft = MatchResult.objects.create(match=self.match, home_score=1,away_score=0,is_published=False)
        self.assertEqual(self.client.patch(f'/api/portal/results/{draft.pk}/', {'is_published':True}, format='json').status_code, 400)

    def test_pending_registration_edit_delete_and_approved_protection(self):
        self.client.force_authenticate(self.owner)
        registration = Registration.objects.create(**self.registration_payload_for_model())
        url = f'/api/registrations/{registration.pk}/'
        self.assertEqual(self.client.patch(url, {'remark':'修改'}, format='json').status_code, 200)
        registration.status = 'approved'; registration.save()
        self.assertEqual(self.client.patch(url, {'remark':'不能修改'}, format='json').status_code, 400)
        self.assertEqual(self.client.delete(url).status_code, 400)
        registration.status = 'rejected'; registration.save()
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_live_chinese_and_images_roundtrip(self):
        response = self.client.post('/api/portal/match-events/', dict(match=self.match.pk, type='text',
            content='中文直播：进球！', images=['/media/live/test.jpg']), format='json')
        self.assertEqual(response.status_code, 201)
        self.client.force_authenticate(None)
        data = self.body(self.client.get(f'/api/portal/match-events/{self.body(response)["id"]}/'))
        self.assertEqual(data['content'], '中文直播：进球！')
        self.assertEqual(data['images'], ['/media/live/test.jpg'])

    def test_lineup_image_and_player_avatar_persist(self):
        response = self.client.post('/api/portal/best-lineups/', dict(title='最佳阵容', image='/media/lineup.jpg',
            players=[dict(name='球员', avatar='/media/avatar.jpg')]), format='json')
        self.assertEqual(response.status_code, 201)
        pk = self.body(response)['id']
        data = self.body(self.client.patch(f'/api/portal/best-lineups/{pk}/', {'description':'修改说明'}, format='json'))
        self.assertEqual((data['image'],data['players'][0]['avatar']),('/media/lineup.jpg','/media/avatar.jpg'))

    def test_approved_registration_publicity_filters_and_safe_fields(self):
        Registration.objects.create(**self.registration_payload_for_model(),status='approved', phone='13800000000')
        self.client.force_authenticate(None)
        data = self.body(self.client.get('/api/portal/publicity/registrations/', {'group_type':'primary','city_code':'510100'}))
        self.assertEqual(data['total'],1)
        row = data['results'][0]
        self.assertNotIn('phone',row)
        self.assertNotIn('registration_players',row)
        self.assertEqual(self.body(self.client.get('/api/portal/publicity/registrations/', {'group_type':'high'}))['total'],0)

    def test_generate_best_uses_confirmed_scores_and_all_ties(self):
        p2 = self.away.players.get()
        ignored = Player.objects.create(name='未确认',team=self.team,id_card=identity(400))
        SelectionScore.objects.create(player=self.player,group_type='primary',technical=Decimal(50),physical=Decimal(40),status='confirmed')
        SelectionScore.objects.create(player=p2,group_type='primary',technical=Decimal(60),physical=Decimal(30),status='publicized')
        SelectionScore.objects.create(player=ignored,group_type='primary',technical=Decimal(99),physical=Decimal(99),status='pending')
        for _ in range(2):
            response = self.client.post('/api/portal/selection-best/generate/', {'group_type':'primary'},format='json')
            self.assertEqual(response.status_code,200)
            self.assertEqual({r['player'] for r in self.body(response)},{self.player.pk,p2.pk})
        self.assertEqual(SelectionBest.objects.count(),2)

    def test_generate_empty_group_has_business_error(self):
        self.assertEqual(self.client.post('/api/portal/selection-best/generate/', {'group_type':'high'},format='json').status_code,400)

    def test_selection_publicity_filters_legacy_results(self):
        SelectionBest.objects.create(player=self.player, group_type='primary',status='publicized')
        SelectionBest.objects.create(player=self.away.players.get(), group_type='high',status='publicized')
        self.client.force_authenticate(None)
        rows=self.body(self.client.get('/api/portal/selection-public/', {'group_type':'primary'}))
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['group_type'],'primary')

    def test_rejecting_approved_player_is_allowed_for_admin(self):
        self.player.status='active';self.player.save()
        self.assertEqual(self.client.post(f'/api/portal/players/{self.player.pk}/review/', {'result':'reject'},format='json').status_code,200)
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.post(f'/api/portal/players/{self.player.pk}/review/', {'result':'approve'},format='json').status_code,403)

    def test_audit_search_alias_and_school_admin_scope(self):
        AuditLog.objects.create(user=self.school_admin,account='本校',role='school_admin',action='命中日志')
        AuditLog.objects.create(user=self.admin,account='其他',role='admin',action='命中日志')
        AuditLog.objects.create(user=self.school_admin,account='本校',role='school_admin',action='无关')
        self.client.force_authenticate(self.school_admin)
        for parameter in ['keyword','search']:
            response=self.client.get('/api/admin/audit-logs/',{parameter:'命中'})
            self.assertEqual(response.status_code,200)
            self.assertEqual(self.body(response)['total'],1)

    def test_school_admin_self_registration_rejected(self):
        self.client.force_authenticate(None)
        response=self.client.post('/api/auth/register/',dict(username='forbidden',password='test123456',role='school_admin',school_code=self.school.pk),format='json')
        self.assertEqual(response.status_code,400)
        self.assertFalse(User.objects.filter(username='forbidden').exists())

    def test_admin_created_school_admin_can_login_and_has_school_code(self):
        response=self.client.post('/api/admin/users/',dict(username='newschooladmin',password='test123456',role='school_admin',school_code=self.school.pk),format='json')
        self.assertEqual(response.status_code,201)
        self.assertTrue(self.body(response)['is_active'])
        self.client.force_authenticate(None)
        response=self.client.post('/api/auth/login/',dict(username='newschooladmin',password='test123456'),format='json')
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.body(response)['user']['school_code'],self.school.pk)

    def test_city_cannot_create_school_admin_outside_region(self):
        self.client.force_authenticate(self.city)
        elsewhere=School.objects.create(code='9999999999',name='外市',city_code='510200',stage='primary')
        response=self.client.post('/api/admin/users/',dict(username='outsider',password='test123456',role='school_admin',school_code=elsewhere.pk),format='json')
        self.assertEqual(response.status_code,400)


class AdditionalBugRegressionTests(TestCase):
    """隔离测试库与合成数据；覆盖接口权限、数据归属及重复操作。"""

    @classmethod
    def setUpTestData(cls):
        BugRegressionTests.setUpTestData.__func__(cls)
        cls.other_school = School.objects.create(code='2234567890', name='外市学校', city_code='510200', stage='primary')
        cls.other_team = Team.objects.create(name='外市队', school=cls.other_school)
        cls.other_player = Player.objects.create(team=cls.other_team, name='外市球员', id_card=identity(201))

    setUp = BugRegressionTests.setUp
    body = BugRegressionTests.body
    registration_payload = BugRegressionTests.registration_payload

    def test_city_cannot_promote_self_or_subordinate(self):
        self.owner.region_code = self.city.region_code
        self.owner.save()
        self.client.force_authenticate(self.city)
        for target in (self.city, self.owner):
            response = self.client.patch(f'/api/admin/users/{target.pk}/', {'role': 'admin'}, format='json')
            self.assertIn(response.status_code, (403, 404))
            target.refresh_from_db()
            self.assertNotEqual(target.role, 'admin')
        self.assertEqual(self.client.get('/api/common/configs/').status_code, 403)

    def test_city_cannot_reset_or_disable_privileged_accounts(self):
        self.admin.region_code = self.city.region_code
        self.admin.save()
        self.client.force_authenticate(self.city)
        for action in ('reset-password', 'toggle-active'):
            self.assertEqual(self.client.post(f'/api/admin/users/{self.admin.pk}/{action}/').status_code, 404)

    def test_city_can_edit_local_user_but_not_move_region(self):
        self.owner.region_code = self.city.region_code
        self.owner.save()
        self.client.force_authenticate(self.city)
        url = f'/api/admin/users/{self.owner.pk}/'
        self.assertEqual(self.client.patch(url, {'real_name': '本地负责人'}, format='json').status_code, 200)
        self.assertEqual(self.client.patch(url, {'region_code': '510200'}, format='json').status_code, 403)

    def test_public_personnel_responses_never_expose_private_fields(self):
        from apps.common.models import SystemConfig
        SystemConfig.objects.update_or_create(key='publicity_enabled', defaults={'value': 'true'})
        self.player.status = 'active'; self.player.save()
        coach = self.team.coaches.get(); coach.status = 'active'; coach.save()
        self.client.force_authenticate(None)
        for endpoint, person in (('players', self.player), ('coaches', coach)):
            for url in (f'/api/portal/{endpoint}/', f'/api/portal/{endpoint}/{person.pk}/', f'/api/portal/publicity/{endpoint}/'):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200, url)
                data = self.body(response)
                rows = data['results'] if isinstance(data, dict) and 'results' in data else data if isinstance(data, list) else [data]
                self.assertTrue(rows, url)
                for row in rows:
                    self.assertTrue({'id_card', 'birth_date', 'phone', 'photo_url', 'registry_no'}.isdisjoint(row), url)

    def test_private_personnel_access_scoped_and_owner_keeps_identity(self):
        self.client.force_authenticate(self.city)
        self.assertEqual(self.client.get(f'/api/portal/players/{self.other_player.pk}/').status_code, 404)
        self.client.force_authenticate(self.owner)
        data = self.body(self.client.get(f'/api/portal/players/{self.player.pk}/'))
        self.assertEqual(data['id_card'], self.player.id_card)
        self.assertEqual(self.client.get(f'/api/portal/players/{self.other_player.pk}/').status_code, 404)

    def test_athlete_coach_and_unbound_school_admin_cannot_submit_registration(self):
        for role in ('athlete', 'coach', 'school_admin', 'personal'):
            user = User.objects.create_user(username=f'outsider_{role}', role=role)
            self.client.force_authenticate(user)
            self.assertEqual(self.client.post('/api/registrations/', self.registration_payload(), format='json').status_code, 403)
        self.assertEqual(Registration.objects.count(), 0)

    def test_city_cannot_submit_registration_for_other_city(self):
        self.client.force_authenticate(self.city)
        payload = self.registration_payload(); payload['team'] = self.other_team.pk
        self.assertEqual(self.client.post('/api/registrations/', payload, format='json').status_code, 403)

    def test_owner_cannot_bypass_personnel_review_using_patch_or_post(self):
        self.player.status = 'rejected'; self.player.save()
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.patch(f'/api/portal/players/{self.player.pk}/', {'status': 'active'}, format='json').status_code, 403)
        self.assertEqual(self.client.post('/api/portal/players/', {'team': self.team.pk, 'name': '绕过审核', 'id_card': identity(500), 'status': 'active'}, format='json').status_code, 403)
        coach = self.team.coaches.get()
        self.assertEqual(self.client.patch(f'/api/portal/coaches/{coach.pk}/', {'status': 'active'}, format='json').status_code, 403)
        self.player.refresh_from_db()
        self.assertEqual(self.player.status, 'rejected')

    def test_city_cannot_write_other_city_team_or_move_local_team(self):
        self.client.force_authenticate(self.city)
        foreign = f'/api/portal/teams/{self.other_team.pk}/'
        self.assertEqual(self.client.patch(foreign, {'intro': '越权'}, format='json').status_code, 404)
        self.assertEqual(self.client.delete(foreign).status_code, 404)
        self.assertEqual(self.client.patch(f'/api/portal/teams/{self.team.pk}/', {'school': self.other_school.pk}, format='json').status_code, 403)
        self.assertEqual(self.client.patch(f'/api/portal/players/{self.player.pk}/', {'team': self.other_team.pk}, format='json').status_code, 403)

    def test_missing_school_or_region_does_not_expand_data_scope(self):
        self.city.region_code = ''; self.city.save()
        self.school_admin.school = None; self.school_admin.save()
        for user in (self.city, self.school_admin):
            self.client.force_authenticate(user)
            for endpoint in ('teams', 'players', 'coaches', 'player-stats'):
                response = self.client.get(f'/api/portal/{endpoint}/')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(self.body(response)['total'], 0)

    def test_stat_summary_filters_player_team_and_combination(self):
        from .models import PlayerMatchStat
        away_player = self.away.players.get()
        PlayerMatchStat.objects.create(match=self.match, player=self.player, team=self.team, goals=2)
        PlayerMatchStat.objects.create(match=self.match, player=away_player, team=self.away, goals=7)
        endpoint = '/api/portal/player-stats/summary/'
        for filters, expected in (({'player_id': self.player.pk}, 2), ({'team_id': self.away.pk}, 7),
                                  ({'player_id': self.player.pk, 'team_id': self.away.pk}, 0), ({}, 9)):
            self.assertEqual(self.body(self.client.get(endpoint, filters))['goals'], expected)

    def test_school_admin_stat_list_detail_summary_are_scoped(self):
        from .models import PlayerMatchStat
        local = PlayerMatchStat.objects.create(match=self.match, player=self.player, team=self.team, goals=2)
        remote = PlayerMatchStat.objects.create(match=self.match, player=self.other_player, team=self.other_team, goals=7)
        self.client.force_authenticate(self.school_admin)
        endpoint = '/api/portal/player-stats/'
        self.assertEqual([row['id'] for row in self.body(self.client.get(endpoint))['results']], [local.pk])
        self.assertEqual(self.client.get(f'{endpoint}{remote.pk}/').status_code, 404)
        self.assertEqual(self.body(self.client.get(endpoint+'summary/'))['goals'], 2)
        self.assertEqual(self.client.get(endpoint+'summary/', {'player_id': self.other_player.pk}).status_code, 403)

    def configure_scoreboard(self):
        self.match.scoreboard_enabled = True; self.match.score_token = 'synthetic-test-token'
        self.match.save()
        return {'match_id': self.match.pk, 'token': self.match.score_token, 'home_score': 2, 'away_score': 1, 'status': 'finished'}

    def test_repeated_scoreboard_push_keeps_published_result(self):
        payload = self.configure_scoreboard()
        result = MatchResult.objects.create(match=self.match, home_score=2, away_score=1, is_published=True)
        self.client.force_authenticate(None)
        for _ in range(2):
            self.assertEqual(self.client.post('/api/scoreboard/push/', payload, format='json').status_code, 200)
        result.refresh_from_db()
        self.assertTrue(result.is_published)
        self.assertEqual(MatchResult.objects.count(), 1)
        self.assertEqual(self.client.post('/api/scoreboard/push/', dict(payload, home_score=3), format='json').status_code, 400)
        result.refresh_from_db(); self.match.refresh_from_db()
        self.assertEqual((result.home_score, self.match.live_home_score), (2, 2))

    def test_scoreboard_rejects_fractional_scores_and_future_completion(self):
        payload = self.configure_scoreboard()
        self.assertEqual(self.client.post('/api/scoreboard/push/', dict(payload, home_score=1.5), format='json').status_code, 400)
        self.match.match_time = timezone.now()+timedelta(days=1); self.match.save()
        self.assertEqual(self.client.post('/api/scoreboard/push/', payload, format='json').status_code, 400)
        self.assertFalse(MatchResult.objects.filter(match=self.match).exists())

    def test_scoreboard_draft_score_change_recomputes_winner(self):
        payload = self.configure_scoreboard()
        self.assertEqual(self.client.post('/api/scoreboard/push/', payload, format='json').status_code, 200)
        self.assertEqual(self.client.post('/api/scoreboard/push/', dict(payload, home_score=0), format='json').status_code, 200)
        result = MatchResult.objects.get(match=self.match)
        self.assertEqual(result.winner_team_id, self.away.pk)
        self.assertFalse(result.is_published)

    def test_regeneration_rejects_stale_winners_without_destroying_results(self):
        a = SelectionScore.objects.create(player=self.player, group_type='primary', technical=90, status='confirmed')
        b = SelectionScore.objects.create(player=self.away.players.get(), group_type='primary', technical=80, status='confirmed')
        endpoint = '/api/portal/selection-best/generate/'
        self.assertEqual(self.client.post(endpoint, {'group_type': 'primary'}, format='json').status_code, 200)
        winner = SelectionBest.objects.get(); winner.status = 'publicized'; winner.save()
        b.technical = 95; b.save()
        self.assertEqual(self.client.post(endpoint, {'group_type': 'primary'}, format='json').status_code, 400)
        winner.refresh_from_db()
        self.assertEqual((winner.player_id, winner.status, SelectionBest.objects.count()), (a.player_id, 'publicized', 1))

    def test_negative_goals_and_unrelated_participants_rejected(self):
        endpoint = '/api/portal/goals/'
        base = {'match': self.match.pk, 'player': self.player.pk, 'goals': 2, 'assists': 0, 'minute': 45}
        for invalid in ({'goals': -3}, {'assists': -2}, {'minute': -10}, {'player': self.other_player.pk}):
            self.assertEqual(self.client.post(endpoint, dict(base, **invalid), format='json').status_code, 400)
        created = self.client.post(endpoint, base, format='json')
        self.assertEqual(created.status_code, 201)
        self.assertEqual(self.client.patch(f'{endpoint}{self.body(created)["id"]}/', {'minute': 67}, format='json').status_code, 200)

    def test_future_published_result_rejected_on_create_and_patch(self):
        self.match.match_time = timezone.now()+timedelta(days=1); self.match.save()
        endpoint = '/api/portal/results/'
        payload = {'match': self.match.pk, 'home_score': 1, 'away_score': 0}
        self.assertEqual(self.client.post(endpoint, payload, format='json').status_code, 400)
        draft = self.client.post(endpoint, dict(payload, is_published=False), format='json')
        self.assertEqual(draft.status_code, 201)
        self.assertEqual(self.client.patch(f'{endpoint}{self.body(draft)["id"]}/', {'is_published': True}, format='json').status_code, 400)

    def test_result_winner_validated_and_recomputed_when_score_changes(self):
        endpoint = '/api/portal/results/'
        payload = {'match': self.match.pk, 'home_score': 2, 'away_score': 0}
        for winner in (self.other_team.pk, self.away.pk):
            self.assertEqual(self.client.post(endpoint, dict(payload, winner_team=winner), format='json').status_code, 400)
        result = self.client.post(endpoint, payload, format='json')
        self.assertEqual(result.status_code, 201)
        url = f'{endpoint}{self.body(result)["id"]}/'
        self.assertEqual(self.body(self.client.patch(url, {'away_score': 3}, format='json'))['winner_team'], self.away.pk)
        self.assertIsNone(self.body(self.client.patch(url, {'home_score': 3}, format='json'))['winner_team'])

    def test_stat_player_update_requires_match_participant_and_rebinds_team(self):
        from .models import PlayerMatchStat
        stat = PlayerMatchStat.objects.create(match=self.match, player=self.player, team=self.team)
        url = f'/api/portal/player-stats/{stat.pk}/'
        orphan = Player.objects.create(name='未分配', id_card=identity(601))
        self.assertEqual(self.client.patch(url, {'player': orphan.pk}, format='json').status_code, 400)
        away = self.away.players.get()
        response = self.client.patch(url, {'player': away.pk}, format='json')
        self.assertEqual(response.status_code, 200)
        stat.refresh_from_db()
        self.assertEqual((stat.player_id, stat.team_id), (away.pk, self.away.pk))


class SecurityFixRegressionTests(TestCase):
    """2026-12-07 复查修复的安全回归：私有附件、富文本边界、绑定统计、
    遴选权限收口、公开查询白名单、历史保护与参数稳定性。"""

    @classmethod
    def setUpTestData(cls):
        BugRegressionTests.setUpTestData.__func__(cls)
        cls.city2 = User.objects.create_user(username='city2', role='city', region_code='510200')

    setUp = BugRegressionTests.setUp
    body = BugRegressionTests.body
    registration_payload = BugRegressionTests.registration_payload

    def make_registration(self, status='pending_school_review'):
        registration = Registration.objects.create(**BugRegressionTests.registration_payload_for_model(self))
        registration.status = status
        registration.save()
        return registration

    # ---------- BUG-01/02/18：私有附件与受控下载 ----------

    def test_registration_attachment_upload_field_and_download_access(self):
        registration = self.make_registration()
        url = f'/api/registrations/{registration.pk}/upload/'
        # 用途白名单（BUG-02）：stamp_file 不接受 zip
        wrong = self.client.post(url, {'field': 'stamp_file', 'file': SimpleUploadedFile('a.zip', b'zip')})
        self.assertEqual(wrong.status_code, 400)
        ok = self.client.post(url, {'field': 'stamp_file',
                                    'file': SimpleUploadedFile('盖章.pdf', b'%PDF-1.4 test')})
        self.assertEqual(ok.status_code, 200)
        # 附件地址是受控下载端点，不再是公开 media 路径
        data = self.body(ok)
        self.assertEqual(data['stamp_file'], f'/api/registrations/{registration.pk}/files/stamp_file/')
        # 匿名/无关账号（外市管理员）不能下载；负责人可以
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(data['stamp_file']).status_code, 401)
        self.client.force_authenticate(self.city2)
        self.assertIn(self.client.get(data['stamp_file']).status_code, (403, 404))
        self.client.force_authenticate(self.owner)
        response = self.client.get(data['stamp_file'])
        self.assertEqual(response.status_code, 200)
        self.assertIn('attachment', response['Content-Disposition'])
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')

    def test_approved_registration_rejects_owner_attachment_replace(self):
        registration = self.make_registration(status='approved')
        self.client.force_authenticate(self.owner)
        response = self.client.post(f'/api/registrations/{registration.pk}/upload/',
                                    {'field': 'stamp_file', 'file': SimpleUploadedFile('b.pdf', b'x')})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(registration.stamp_file)

    # ---------- BUG-03：富文本边界 ----------

    def test_news_rich_text_sanitized_on_write_and_read(self):
        payload = {'title': '测试新闻', 'summary': '摘要',
                   'content': '<p>正常段落</p><script>alert(1)</script>'
                              '<img src="javascript:alert(2)"><a href="javascript:x">链</a>'
                              '<a href="https://example.com">外链</a>'}
        response = self.client.post('/api/portal/news/', payload, format='json')
        self.assertEqual(response.status_code, 201)
        content = self.body(self.client.get(f'/api/portal/news/{self.body(response)["id"]}/'))['content']
        self.assertNotIn('<script', content)
        self.assertNotIn('alert', content)
        self.assertNotIn('javascript:', content)
        self.assertIn('<p>正常段落</p>', content)
        self.assertIn('href="https://example.com"', content)
        self.assertIn('rel="noopener"', content)

    # ---------- BUG-04：账号-球员验证绑定 ----------

    def test_bind_account_gates_personal_stats(self):
        athlete = User.objects.create_user(username='player1', role='athlete', id_card=identity(1))
        self.client.post(f'/api/portal/players/{self.player.pk}/bind-account/',
                         {'username': 'player1'}, format='json')
        self.client.force_authenticate(athlete)
        data = self.body(self.client.get('/api/portal/player-stats/mine/'))
        self.assertEqual(data['player']['id'], self.player.pk)
        # 解绑后统计不可见
        self.client.force_authenticate(self.admin)
        self.client.post(f'/api/portal/players/{self.player.pk}/unbind-account/',
                         {'username': 'player1'}, format='json')
        self.client.force_authenticate(athlete)
        data = self.body(self.client.get('/api/portal/player-stats/mine/'))
        self.assertIsNone(data['player'])
        self.assertIn('绑定', data['hint'])

    def test_foreign_city_admin_cannot_bind_or_unbind(self):
        self.client.force_authenticate(self.city2)
        for action in ('bind-account', 'unbind-account'):
            response = self.client.post(f'/api/portal/players/{self.player.pk}/{action}/',
                                        {'username': 'anyone'}, format='json')
            self.assertIn(response.status_code, (403, 404))

    # ---------- BUG-05：比赛管理数据域 ----------

    def test_match_and_child_writes_check_city_domain(self):
        self.client.force_authenticate(self.city2)
        match_url = f'/api/portal/matches/{self.match.pk}/'
        self.assertEqual(self.client.patch(match_url, {'venue': '越权场地'}, format='json').status_code, 403)
        self.assertEqual(self.client.delete(match_url).status_code, 403)
        goal = self.client.post('/api/portal/goals/', {'match': self.match.pk, 'player': self.player.pk,
                                                        'goals': 1}, format='json')
        self.assertEqual(goal.status_code, 403)
        event = self.client.post('/api/portal/match-events/', {'match': self.match.pk, 'content': 'x'})
        self.assertEqual(event.status_code, 403)
        result = self.client.post('/api/portal/results/', {'match': self.match.pk,
                                                            'home_score': 1, 'away_score': 0}, format='json')
        self.assertIn(result.status_code, (403, 400))  # 403（授权）或此前置校验 400 均不可写入
        self.assertFalse(MatchResult.objects.filter(match=self.match).exists())

    # ---------- BUG-06/08：遴选数据集与公示动作 ----------

    def test_selection_datasets_require_login(self):
        self.client.force_authenticate(None)
        for endpoint in ('/api/portal/selection-scores/', '/api/portal/selection-best/'):
            self.assertEqual(self.client.get(endpoint).status_code, 401)

    def test_selection_best_status_only_via_controlled_actions(self):
        SelectionScore.objects.create(player=self.player, group_type='primary',
                                      technical=Decimal(90), status='confirmed')
        self.client.post('/api/portal/selection-best/generate/', {'group_type': 'primary'}, format='json')
        best = SelectionBest.objects.get()
        # 通用写入口不能直接改公示状态（read_only 忽略）
        self.client.patch(f'/api/portal/selection-best/{best.pk}/', {'status': 'publicized'}, format='json')
        best.refresh_from_db()
        self.assertEqual(best.status, 'pending')
        # 受控公示/撤回动作仅省级管理员
        self.client.force_authenticate(self.city)
        self.assertEqual(self.client.post(f'/api/portal/selection-best/{best.pk}/publicize/').status_code, 403)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.client.post(f'/api/portal/selection-best/{best.pk}/publicize/').status_code, 200)
        best.refresh_from_db()
        self.assertEqual(best.status, 'publicized')
        self.assertEqual(self.client.post(f'/api/portal/selection-best/{best.pk}/revoke-publicity/').status_code, 200)
        best.refresh_from_db()
        self.assertEqual(best.status, 'pending')

    def test_selection_score_write_role_and_bounds(self):
        # 普通负责人不能录入评分；负分/超限拒绝（BUG-08/19）
        self.client.force_authenticate(self.owner)
        response = self.client.post('/api/portal/selection-scores/',
                                    {'player': self.player.pk, 'group_type': 'primary',
                                     'technical': 50, 'physical': 50}, format='json')
        self.assertEqual(response.status_code, 403)
        self.client.force_authenticate(self.city)
        for values in ({'technical': -1}, {'physical': 101}):
            response = self.client.post('/api/portal/selection-scores/',
                                        dict({'player': self.player.pk, 'group_type': 'primary',
                                              'technical': 50, 'physical': 50}, **values), format='json')
            self.assertEqual(response.status_code, 400)

    # ---------- BUG-07：公开查询白名单 ----------

    def test_public_player_query_ignores_private_filters(self):
        from apps.common.models import SystemConfig
        SystemConfig.objects.update_or_create(key='publicity_enabled', defaults={'value': 'true'})
        self.player.status = 'active'; self.player.save()
        other = self.away.players.get(); other.status = 'active'; other.save()
        self.client.force_authenticate(None)
        response = self.client.get('/api/portal/players/', {'id_card': identity(1)})
        data = self.body(response)
        self.assertEqual(data['total'], 2)  # 身份证过滤对公开查询被忽略，不暴露存在性

    # ---------- BUG-09/10/17：学籍派生、关键变更重审、历史保护 ----------

    def test_player_school_derived_from_team_on_create(self):
        response = self.client.post('/api/portal/players/',
                                    {'team': self.team.pk, 'name': '新球员', 'id_card': identity(700)})
        self.assertEqual(response.status_code, 201)
        player = Player.objects.get(id_card=identity(700))
        self.assertEqual(player.school_id, self.team.school_id)

    def test_key_identity_change_resets_active_status(self):
        self.player.status = 'active'; self.player.save()
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.patch(f'/api/portal/players/{self.player.pk}/',
                                          {'name': '改名'}, format='json').status_code, 200)
        self.player.refresh_from_db()
        self.assertEqual(self.player.status, 'pending')

    def test_player_with_match_history_cannot_be_deleted(self):
        from .models import PlayerMatchStat
        # 先补第二名球员，避开“至少保留一名成员”拦截，专门验证历史保护分支
        Player.objects.create(team=self.team, name='二号球员', id_card=identity(701))
        PlayerMatchStat.objects.create(match=self.match, player=self.player, team=self.team)
        response = self.client.delete(f'/api/portal/players/{self.player.pk}/')
        self.assertEqual(response.status_code, 400)
        self.assertIn('历史', response.json()['message'])
        self.assertTrue(Player.objects.filter(pk=self.player.pk).exists())

    # ---------- BUG-12：赛果-战报同步 ----------

    def test_result_lifecycle_syncs_auto_report(self):
        endpoint = '/api/portal/results/'
        payload = {'match': self.match.pk, 'home_score': 2, 'away_score': 0}
        result = self.client.post(endpoint, payload, format='json')
        url = f'{endpoint}{self.body(result)["id"]}/'
        report = News.objects.get(match=self.match)
        self.assertTrue(report.is_published)
        # 改分 → 战报内容同步刷新
        self.client.patch(url, {'away_score': 3}, format='json')
        report.refresh_from_db()
        self.assertIn('2:3', report.summary)
        # 撤回 → 战报下线；重新发布 → 恢复
        self.client.patch(url, {'is_published': False}, format='json')
        report.refresh_from_db()
        self.assertFalse(report.is_published)
        self.client.patch(url, {'is_published': True}, format='json')
        report.refresh_from_db()
        self.assertTrue(report.is_published)

    # ---------- BUG-13：参赛核验 ----------

    def test_verify_athlete_unknown_match_fails_with_reason(self):
        url = '/api/portal/verify/'
        response = self.client.get(url, {'id_card': identity(1), 'match': 999999})
        data = self.body(response)
        self.assertEqual(data['verify_result'], 'fail')
        self.assertIn('场次不存在', data['verify_result_display'])
        self.assertNotIn('id_card', data)

    # ---------- BUG-14：报名组别一致性 ----------

    def test_registration_group_mismatch_and_derivation(self):
        payload = self.registration_payload()
        payload['group_type'] = 'high'
        self.client.force_authenticate(self.owner)
        self.assertEqual(self.client.post('/api/registrations/', payload, format='json').status_code, 400)
        payload['group_type'] = 'primary'
        response = self.client.post('/api/registrations/', payload, format='json')
        self.assertEqual(response.status_code, 200)
        registration = Registration.objects.get(pk=self.body(response)['id'])
        self.assertEqual(registration.group_type, 'primary')

    # ---------- BUG-15：参数稳定性 ----------

    def test_bad_query_params_return_400_not_500(self):
        for url, params in (('/api/portal/stats/ranking/', {'group_type': 'hack', 'limit': 'abc'}),
                            ('/api/portal/stats/standings/', {'group_type': '%'}),
                            ('/api/portal/tournaments/', {'group_type': 'junk'}),
                            ('/api/portal/goals/', {'match': 'NaN'}),
                            ('/api/registrations/', {'tournament': 'x'})):
            self.client.force_authenticate(self.admin)
            response = self.client.get(url, params)
            self.assertEqual(response.status_code, 400, f'{url} {params}')
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get('/api/portal/stats/ranking/', {'limit': 'abc'}).status_code, 400)

    # ---------- BUG-16：对阵历史锁定 ----------

    def test_match_with_history_cannot_change_teams(self):
        from .models import GoalRecord
        third = Team.objects.create(name='第三队', school=self.school)
        Player.objects.create(team=third, school=self.school, name='三号', id_card=identity(702))
        Coach.objects.create(team=third, name='三号教练', id_card=identity(703, '19800101'))
        self.client.post('/api/portal/goals/', {'match': self.match.pk, 'player': self.player.pk,
                                                'goals': 1}, format='json')
        self.assertTrue(GoalRecord.objects.filter(match=self.match).exists())
        response = self.client.patch(f'/api/portal/matches/{self.match.pk}/',
                                     {'home_team': third.pk}, format='json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('明细', response.json()['message'])

    # ---------- BUG-20：个人材料台账 ----------

    def test_user_material_lifecycle_and_access(self):
        athlete = User.objects.create_user(username='owner2', role='athlete')
        self.client.force_authenticate(athlete)
        upload = self.client.post('/api/portal/my-materials/', {'scene': 'resume', 'title': '获奖证明',
                                                                'file': SimpleUploadedFile('a.jpg', b'jpg')})
        self.assertEqual(upload.status_code, 201)
        material_id = self.body(upload)['id']
        self.assertEqual(len(self.body(self.client.get('/api/portal/my-materials/'))['results']), 1)
        # 本人可下载；他人被拒（外市管理员/未登录）
        download_url = f'/api/portal/my-materials/{material_id}/download/'
        self.assertEqual(self.client.get(download_url).status_code, 200)
        self.client.force_authenticate(self.city2)
        self.assertIn(self.client.get(download_url).status_code, (403, 404))
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(download_url).status_code, 401)
        # 删除限本人
        self.client.force_authenticate(athlete)
        self.assertEqual(self.client.delete(f'/api/portal/my-materials/{material_id}/').status_code, 204)

    # ---------- BUG-21：球队履历 ----------

    def test_team_history_lists_published_results_only(self):
        MatchResult.objects.create(match=self.match, home_score=1, away_score=0, is_published=True)
        response = self.client.get(f'/api/portal/teams/{self.team.pk}/history/')
        data = self.body(response)
        self.assertEqual(data['total'], 1)
        row = data['matches'][0]
        self.assertEqual(row['outcome'], '胜')
        self.assertEqual(row['opponent'], '客队')
