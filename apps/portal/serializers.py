"""序列化器：输出字段名与前端 src/api/types.ts 严格对齐"""
import re

from django.db import transaction
from django.utils import timezone
from django.utils.html import escape
from rest_framework import serializers

from apps.common.sanitize import sanitize_html
from apps.common.validators import validate_identity

from .models import (
    Banner, BestLineup, BestLineupPlayer, Coach, GoalRecord, Highlight, LiveStream,
    Match, MatchEvent, MatchResult, News, Partner, Penalty, Player, PlayerMatchStat, Policy, Referee,
    Registration, RegistrationPlayer, ReviewLog, SelectionBest, SelectionScore, Team, Tournament,
    TournamentPhoto, UserMaterial,
)


class TournamentSerializer(serializers.ModelSerializer):
    status_display = serializers.SerializerMethodField()
    level_display = serializers.CharField(source='get_level_display', read_only=True)
    registration_status = serializers.CharField(read_only=True)
    registration_status_display = serializers.CharField(read_only=True)

    def get_status_display(self, obj):
        return obj.registration_status_display if obj.status == 'signing' else obj.get_status_display()

    class Meta:
        model = Tournament
        fields = ['id', 'name', 'level', 'level_display', 'group_types', 'organizer', 'sign_start_at', 'sign_end_at',
                  'status', 'status_display', 'registration_status', 'registration_status_display', 'created_at', 'updated_at']

    def validate(self, attrs):
        # 报名窗口校验：截止必须晚于开始（PATCH 时与现有值合并判断）
        start = attrs.get('sign_start_at', getattr(self.instance, 'sign_start_at', None))
        end = attrs.get('sign_end_at', getattr(self.instance, 'sign_end_at', None))
        if start and end and start >= end:
            raise serializers.ValidationError({'sign_end_at': '报名截止时间必须晚于报名开始时间'})
        state = attrs.get('status', getattr(self.instance, 'status', 'pending'))
        if state == 'finished' and start and start > timezone.now():
            raise serializers.ValidationError({'status': '报名尚未开始的赛事不能设置为已结束'})
        return attrs


class TeamSerializer(serializers.ModelSerializer):
    group_type_display = serializers.CharField(read_only=True)
    school_name = serializers.CharField(read_only=True)
    school_code = serializers.CharField(source='school.code', read_only=True, default='')
    city_name = serializers.SerializerMethodField()
    owner_name = serializers.CharField(source='owner.real_name', read_only=True, default='')

    class Meta:
        model = Team
        fields = ['id', 'name', 'school', 'school_code', 'school_name', 'city_code', 'city_name',
                  'group_type', 'group_type_display', 'founded_at', 'captain', 'intro',
                  'flag_url', 'emblem_url', 'group_photo_url', 'honor_files',
                  'owner', 'owner_name', 'is_active', 'created_at', 'updated_at']

    def get_city_name(self, obj) -> str:
        from apps.common.models import Region
        region = Region.objects.filter(code=obj.city_code).first()
        return region.name if region else ''


class PersonPrivacyMixin:
    def to_representation(self, instance):
        data = super().to_representation(instance)
        request = self.context.get('request')
        user = request.user if request else None
        team = instance.team
        private = user and user.is_authenticated and (
            user.role == 'admin'
            or (user.role == 'city' and user.region_code and team and team.city_code == user.region_code)
            or (user.role == 'school_admin' and user.school_id and team and team.school_id == user.school_id)
            or (user.role == 'school' and team and team.owner_id == user.id)
        )
        if not private:
            data = {key: value for key, value in data.items() if key in self.public_fields}
        return data


class PlayerSerializer(PersonPrivacyMixin, serializers.ModelSerializer):
    public_fields = {'id', 'name', 'team', 'team_name', 'group_type_display', 'position', 'jersey_number'}
    team_name = serializers.CharField(read_only=True)
    group_type_display = serializers.CharField(read_only=True)
    school_name = serializers.CharField(read_only=True)
    school_code = serializers.CharField(source='school.code', read_only=True, default='')
    status_display = serializers.SerializerMethodField()

    class Meta:
        model = Player
        fields = ['id', 'team', 'team_name', 'group_type_display', 'name', 'gender', 'birth_date',
                  'id_card', 'school', 'school_code', 'school_name', 'grade', 'registry_no',
                  'position', 'jersey_number', 'phone', 'photo_url', 'intro',
                  'status', 'status_display', 'is_active', 'created_at', 'updated_at']

    def get_status_display(self, obj) -> str:
        return dict(Player.STATUS_CHOICES).get(obj.status, obj.status)

    def validate(self, attrs):
        attrs = validate_identity(attrs, self.instance)
        if 'id_card' in attrs:
            qs = Player.objects.filter(id_card__iexact=attrs['id_card'])
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError({'id_card': '该身份证号的球员已存在'})
        # 学籍学校派生（BUG-09）：报送未填学籍学校时由所属球队学校统一派生，
        # 避免校审/遴选查询依赖的 Player.school 落空；跨校学籍需显式填写。
        team = attrs.get('team', getattr(self.instance, 'team', None))
        if team is not None and not attrs.get('school', getattr(self.instance, 'school', None)):
            if team.school_id:
                attrs['school'] = team.school
        return attrs


class CoachSerializer(PersonPrivacyMixin, serializers.ModelSerializer):
    public_fields = {'id', 'name', 'team', 'team_name', 'category', 'cert_level'}
    team_name = serializers.CharField(read_only=True)
    status_display = serializers.SerializerMethodField()

    class Meta:
        model = Coach
        fields = ['id', 'name', 'gender', 'birth_date', 'id_card', 'phone', 'unit_name', 'years',
                  'cert_level', 'category', 'team', 'team_name', 'intro',
                  'status', 'status_display', 'created_at', 'updated_at']

    def get_status_display(self, obj) -> str:
        return dict(Coach.STATUS_CHOICES).get(obj.status, obj.status)

    def validate(self, attrs):
        attrs = validate_identity(attrs, self.instance)
        if 'id_card' in attrs:
            qs = Coach.objects.filter(id_card__iexact=attrs['id_card'])
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError({'id_card': '该身份证号的教练已存在'})
        return attrs


class InitialPlayerSerializer(PlayerSerializer):
    class Meta(PlayerSerializer.Meta):
        fields = [f for f in PlayerSerializer.Meta.fields if f not in ('team', 'status', 'is_active')]


class InitialCoachSerializer(CoachSerializer):
    class Meta(CoachSerializer.Meta):
        fields = [f for f in CoachSerializer.Meta.fields if f not in ('team', 'status')]


class TeamCreateSerializer(TeamSerializer):
    players = InitialPlayerSerializer(many=True, write_only=True, min_length=1)
    coaches = InitialCoachSerializer(many=True, write_only=True, min_length=1)

    class Meta(TeamSerializer.Meta):
        fields = TeamSerializer.Meta.fields + ['players', 'coaches']
        read_only_fields = ['owner']

    def validate(self, attrs):
        for key in ('players', 'coaches'):
            cards = [item['id_card'] for item in attrs[key]]
            if len(cards) != len(set(cards)):
                raise serializers.ValidationError({key: '初始成员列表中存在重复身份证号'})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        players = validated_data.pop('players')
        coaches = validated_data.pop('coaches')
        team = super().create(validated_data)
        for item in players:
            if team.school_id and not item.get('school'):
                item['school'] = team.school
            Player.objects.create(team=team, **item)
        for item in coaches:
            Coach.objects.create(team=team, **item)
        return team


def validate_match_roster(match=None, home=None, away=None):
    home = home or (match.home_team if match else None)
    away = away or (match.away_team if match else None)
    for field, team in (('home_team', home), ('away_team', away)):
        if team and (not team.players.exists() or not team.coaches.exists()):
            raise serializers.ValidationError({field: '双方球队均须至少有一名球员和一名教练'})


class ReviewLogSerializer(serializers.ModelSerializer):
    operator_name = serializers.CharField(source='operator.real_name', read_only=True, default='')

    class Meta:
        model = ReviewLog
        fields = ['id', 'stage', 'result', 'reason', 'operator', 'operator_name', 'created_at']


class RegistrationPlayerSerializer(serializers.ModelSerializer):
    class Meta:
        model = RegistrationPlayer
        fields = ['id', 'name', 'id_card', 'jersey_number', 'position']


class RegistrationListSerializer(serializers.ModelSerializer):
    """列表用：字段与前端 MyRegistrations/初审/终审三页对齐"""

    tournament_name = serializers.CharField(source='tournament.name', read_only=True)
    group_type_display = serializers.CharField(source='get_group_type_display', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)

    class Meta:
        model = Registration
        fields = ['id', 'tournament', 'tournament_name', 'team', 'team_name', 'group_type',
                  'group_type_display', 'city_code', 'city_name', 'leader_name', 'phone',
                  'player_count', 'coach_name', 'status', 'status_display', 'submit_time']


class RegistrationPublicSerializer(RegistrationListSerializer):
    """公示仅包含球队及审核结果，不包含联系人、身份证和材料地址。"""
    class Meta(RegistrationListSerializer.Meta):
        fields = ['id', 'tournament', 'tournament_name', 'team', 'team_name', 'group_type',
                  'group_type_display', 'city_code', 'city_name', 'player_count', 'status',
                  'status_display', 'submit_time']


class RegistrationSerializer(RegistrationListSerializer):
    """详情用：附球员名单、附件（私有存储，走受控下载接口）与审核记录"""

    review_logs = ReviewLogSerializer(many=True, read_only=True)
    registration_players = RegistrationPlayerSerializer(many=True, read_only=True)
    ATTACHMENT_FIELDS = ('player_excel', 'photo_zip', 'stamp_file')

    class Meta(RegistrationListSerializer.Meta):
        fields = RegistrationListSerializer.Meta.fields + [
            'remark', 'player_excel', 'photo_zip', 'stamp_file',
            'review_logs', 'registration_players', 'updated_at',
        ]

    def to_representation(self, instance):
        # 私密附件（BUG-01）：FileField 原值是私有存储路径，不能当公开地址下发；
        # 统一替换为带业务鉴权的受控下载地址，匿名/越权请求在下载视图里拒绝。
        data = super().to_representation(instance)
        for field in self.ATTACHMENT_FIELDS:
            if data.get(field):
                data[field] = f'/api/registrations/{instance.pk}/files/{field}/'
        return data


class RegistrationWriteSerializer(serializers.ModelSerializer):
    """球队提交/修改报名"""

    class Meta:
        model = Registration
        fields = ['tournament', 'team', 'group_type', 'leader_name', 'phone', 'player_count',
                  'coach_name', 'remark', 'player_excel', 'photo_zip', 'stamp_file']

    def validate(self, attrs):
        team = attrs.get('team', getattr(self.instance, 'team', None))
        tournament = attrs.get('tournament', getattr(self.instance, 'tournament', None))
        if team and not team.group_type:
            raise serializers.ValidationError({'team': '球队未设置组别，请先完善球队信息'})
        if team and tournament:
            existing = Registration.objects.filter(team=team, tournament=tournament)
            if self.instance:
                existing = existing.exclude(pk=self.instance.pk)
            if existing.exists():
                raise serializers.ValidationError({'team': '该球队已报名本次赛事，请修改原报名记录'})
            # 组别唯一规则（BUG-14）：报名组别以球队组别为准由服务端派生；
            # 赛事设组时校验覆盖球队组别（未设组 = 不限制组别），拒绝不一致输入。
            if tournament.group_types and team.group_type not in tournament.group_types:
                raise serializers.ValidationError(
                    {'group_type': f'赛事组别不含球队组别 {team.get_group_type_display()}，球队不能报名该赛事'})
            if 'group_type' in attrs and attrs['group_type'] != team.group_type:
                raise serializers.ValidationError(
                    {'group_type': f'报名组别必须与球队组别一致（{team.get_group_type_display()}），由球队信息决定'})
        if self.instance and any(
            name in attrs and attrs[name].pk != getattr(self.instance, name + '_id')
            for name in ('team', 'tournament')
        ):
            raise serializers.ValidationError({'team': '已有报名不能更换球队或赛事，请使用原报名记录'})
        if team and team.group_type:
            attrs['group_type'] = team.group_type  # 服务端统一派生，不信任前端传值
        return attrs


class MatchResultSerializer(serializers.ModelSerializer):
    winner_team_name = serializers.CharField(read_only=True)

    class Meta:
        model = MatchResult
        fields = ['id', 'match', 'home_score', 'away_score', 'winner_team', 'winner_team_name',
                  'remark', 'is_published', 'published_at']

    def validate(self, attrs):
        match = attrs.get('match', getattr(self.instance, 'match', None))
        if self.instance and 'match' in attrs and attrs['match'] != self.instance.match:
            # 赛果与对阵的关系按生命周期固定（BUG-16）：已有赛果不能改挂到别的比赛
            raise serializers.ValidationError({'match': '赛果所属比赛不能变更'})
        if attrs.get('is_published', getattr(self.instance, 'is_published', True)):
            validate_match_roster(match=match)
            if match and match.match_time > timezone.now():
                raise serializers.ValidationError({'match': '比赛尚未开始，不能发布赛果'})
        for field in ('home_score', 'away_score'):
            if attrs.get(field, 0) < 0:
                raise serializers.ValidationError({field: '比分不能为负数'})
        home = attrs.get('home_score', getattr(self.instance, 'home_score', 0))
        away = attrs.get('away_score', getattr(self.instance, 'away_score', 0))
        if match:
            winner = attrs.get('winner_team')
            expected_id = match.home_team_id if home > away else match.away_team_id if away > home else None
            if winner and (winner.pk not in (match.home_team_id, match.away_team_id)
                           or (expected_id and winner.pk != expected_id)):
                raise serializers.ValidationError({'winner_team': '获胜方必须是参赛球队且与比分一致'})
            if 'winner_team' not in attrs:
                # 修改比分后重新推断，避免沿用原来胜方；未修改比分时保留平局决胜结果。
                if not self.instance or {'home_score', 'away_score', 'match'} & attrs.keys():
                    attrs['winner_team'] = Team.objects.filter(pk=expected_id).first() if expected_id else None
        return attrs


class MatchSerializer(serializers.ModelSerializer):
    group_type_display = serializers.CharField(read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    home_team_name = serializers.CharField(source='home_team.name', read_only=True)
    away_team_name = serializers.CharField(source='away_team.name', read_only=True)
    live_phase_display = serializers.CharField(read_only=True)
    result = serializers.SerializerMethodField()
    created_by_name = serializers.CharField(source='created_by.real_name', read_only=True, default='')

    class Meta:
        model = Match
        fields = ['id', 'tournament', 'tournament_name', 'group_type', 'group_type_display',
                  'round_name', 'home_team', 'home_team_name', 'away_team', 'away_team_name',
                  'match_time', 'venue', 'status', 'status_display', 'remark', 'result',
                  'scoreboard_enabled', 'live_home_score', 'live_away_score',
                  'live_phase', 'live_phase_display', 'live_pushed_at',
                  'created_by_name', 'created_at', 'updated_at']

    def validate(self, attrs):
        home = attrs.get('home_team', getattr(self.instance, 'home_team', None))
        away = attrs.get('away_team', getattr(self.instance, 'away_team', None))
        validate_match_roster(home=home, away=away)
        if home == away:
            raise serializers.ValidationError({'away_team': '主客队不能是同一球队'})
        match_time = attrs.get('match_time', getattr(self.instance, 'match_time', None))
        state = attrs.get('status', getattr(self.instance, 'status', 'scheduled'))
        if state == 'finished' and match_time and match_time > timezone.now():
            raise serializers.ValidationError({'status': '尚未开始的比赛不能设置为已结束'})
        duplicate = Match.objects.filter(home_team=home, away_team=away, match_time=match_time)
        if self.instance:
            duplicate = duplicate.exclude(pk=self.instance.pk)
        if duplicate.exists():
            raise serializers.ValidationError({'detail': '相同主客队与比赛时间的对阵已存在'})
        if self.instance and self._has_history(self.instance):
            # 历史关联锁定（BUG-16）：已有比分/进球/统计等明细后不能再更换参赛方/赛事/组别，
            # 否则旧明细仍指向原球队，破坏比赛历史；更正走先清理明细的专用流程。
            for field in ('home_team', 'away_team', 'tournament', 'group_type'):
                if field not in attrs:
                    continue
                incoming, current = attrs[field], getattr(self.instance, field)
                changed = (incoming.pk != current.pk) if hasattr(incoming, 'pk') else (incoming != current)
                if changed:
                    raise serializers.ValidationError(
                        {field: '本场已有比赛明细（赛果/进球/统计等），不能变更参赛方或赛事归属'})
        return attrs

    @staticmethod
    def _has_history(instance):
        return (GoalRecord.objects.filter(match=instance).exists()
                or Penalty.objects.filter(match=instance).exists()
                or PlayerMatchStat.objects.filter(match=instance).exists()
                or MatchEvent.objects.filter(match=instance).exists()
                or hasattr(instance, 'result'))

    def get_result(self, obj):
        """赛果仅对已发布件返回：待发布草稿（含计分板完赛推送）不向公开侧泄露"""
        result = getattr(obj, 'result', None)
        if result is None:
            return None
        user = self.context['request'].user
        if user.is_authenticated and user.role in ('admin', 'city'):
            return MatchResultSerializer(result).data
        return MatchResultSerializer(result).data if result.is_published else None


def validate_participant(attrs, instance=None):
    match = attrs.get('match', getattr(instance, 'match', None))
    player = attrs.get('player', getattr(instance, 'player', None))
    if match and player and (not player.team_id or player.team_id not in (match.home_team_id, match.away_team_id)):
        raise serializers.ValidationError({'player': '球员必须属于本场比赛的参赛球队'})


class GoalRecordSerializer(serializers.ModelSerializer):
    player_name = serializers.CharField(source='player.name', read_only=True)
    team_name = serializers.CharField(source='player.team.name', read_only=True, default='')

    class Meta:
        model = GoalRecord
        fields = ['id', 'match', 'player', 'player_name', 'team_name', 'goals', 'assists',
                  'minute', 'note', 'created_at', 'updated_at']

    def validate(self, attrs):
        validate_participant(attrs, self.instance)
        for field in ('goals', 'assists', 'minute'):
            if attrs.get(field) is not None and attrs[field] < 0:
                raise serializers.ValidationError({field: '不能为负数'})
        return attrs


class PenaltySerializer(serializers.ModelSerializer):
    player_name = serializers.CharField(source='player.name', read_only=True)

    class Meta:
        model = Penalty
        fields = ['id', 'match', 'player', 'player_name', 'type', 'minute', 'reason', 'created_at']

    def validate(self, attrs):
        validate_participant(attrs, self.instance)
        if attrs.get('minute') is not None and attrs['minute'] < 0:
            raise serializers.ValidationError({'minute': '不能为负数'})
        return attrs


class RefereeSerializer(serializers.ModelSerializer):
    role_display = serializers.CharField(source='get_role_display', read_only=True)

    class Meta:
        model = Referee
        fields = ['id', 'match', 'name', 'role', 'role_display', 'cert_level']


class MatchEventSerializer(serializers.ModelSerializer):
    type_display = serializers.CharField(source='get_type_display', read_only=True)
    images = serializers.ListField(child=serializers.CharField(max_length=500), required=False, max_length=9)

    class Meta:
        model = MatchEvent
        fields = ['id', 'match', 'minute', 'type', 'type_display', 'content', 'images', 'published_at']


class LiveStreamSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    match_display = serializers.CharField(source='__str__', read_only=True)

    class Meta:
        model = LiveStream
        fields = ['id', 'match', 'match_display', 'platform', 'url', 'status', 'status_display', 'created_at']


class RichTextMixin:
    """富文本统一边界（BUG-03）：入库前白名单清理，出库再清理一遍兜住历史存量数据。"""

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if 'content' in data and data['content']:
            data['content'] = sanitize_html(data['content'])
        return data

    def validate_content(self, value):
        return sanitize_html(value) if value else value


class NewsSerializer(RichTextMixin, serializers.ModelSerializer):
    category_display = serializers.CharField(read_only=True)
    created_by_name = serializers.CharField(source='created_by.real_name', read_only=True, default='')
    tournament_name = serializers.CharField(source='tournament.name', read_only=True, default='')

    class Meta:
        model = News
        fields = ['id', 'title', 'summary', 'cover', 'content', 'source', 'category',
                  'category_display', 'tournament', 'tournament_name', 'match',
                  'ai_generated', 'is_top', 'is_published', 'published_at', 'view_count',
                  'created_by_name', 'created_at', 'updated_at']


class PolicySerializer(RichTextMixin, serializers.ModelSerializer):
    created_by_name = serializers.CharField(source='created_by.real_name', read_only=True, default='')

    class Meta:
        model = Policy
        fields = ['id', 'title', 'summary', 'cover', 'content', 'issuing_org', 'is_published',
                  'published_at', 'created_by_name', 'created_at', 'updated_at']


class BannerSerializer(serializers.ModelSerializer):
    link_news_title = serializers.CharField(source='link_news.title', read_only=True, default='')

    class Meta:
        model = Banner
        fields = ['id', 'title', 'image', 'link_url', 'link_news', 'link_news_title',
                  'sort', 'is_active', 'start_at', 'end_at', 'created_at']


class PartnerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Partner
        fields = ['id', 'name', 'logo', 'website_url', 'sort', 'is_active', 'created_at']


class HighlightSerializer(serializers.ModelSerializer):
    match_display = serializers.CharField(source='match.__str__', read_only=True, default='')

    class Meta:
        model = Highlight
        fields = ['id', 'title', 'description', 'image', 'video_url', 'match', 'match_display',
                  'is_published', 'published_at', 'created_at']


class BestLineupPlayerSerializer(serializers.ModelSerializer):
    class Meta:
        model = BestLineupPlayer
        fields = ['id', 'name', 'team_name', 'position', 'jersey_number', 'avatar', 'sort']


class BestLineupSerializer(serializers.ModelSerializer):
    group_type_display = serializers.CharField(source='get_group_type_display', read_only=True)
    match_display = serializers.CharField(source='match.__str__', read_only=True, default='')
    players = BestLineupPlayerSerializer(many=True, read_only=True, source='lineup_players')

    class Meta:
        model = BestLineup
        fields = ['id', 'title', 'image', 'tournament_name', 'group_type', 'group_type_display',
                  'formation', 'match', 'match_display', 'description', 'is_published',
                  'published_at', 'players', 'created_at']


class BestLineupWriteSerializer(serializers.ModelSerializer):
    """发布最佳阵容：players 传数组整体替换明细"""

    players = BestLineupPlayerSerializer(many=True, required=False, write_only=True)

    class Meta:
        model = BestLineup
        fields = ['title', 'image', 'tournament_name', 'group_type', 'formation', 'match',
                  'description', 'is_published', 'players']

    def create(self, validated_data):
        players = validated_data.pop('players', [])
        lineup = BestLineup.objects.create(**validated_data)
        self._replace_players(lineup, players)
        return lineup

    def update(self, instance, validated_data):
        players = validated_data.pop('players', None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if players is not None:
            self._replace_players(instance, players)
        return instance

    @staticmethod
    def _replace_players(lineup, players):
        lineup.lineup_players.all().delete()
        for index, item in enumerate(players, start=1):
            BestLineupPlayer.objects.create(lineup=lineup, sort=item.get('sort', index), **{
                k: v for k, v in item.items() if k != 'sort'
            })


class TournamentPhotoSerializer(serializers.ModelSerializer):
    """赛事照片：tournament_name 供门户与管理端展示"""

    tournament_name = serializers.CharField(source='tournament.name', read_only=True)

    class Meta:
        model = TournamentPhoto
        fields = ['id', 'tournament', 'tournament_name', 'title', 'image', 'sort',
                  'is_published', 'created_at']


class SelectionScoreSerializer(serializers.ModelSerializer):
    player_name = serializers.CharField(read_only=True)
    player_team = serializers.CharField(source='player.team.name', read_only=True, default='')
    player_school = serializers.CharField(source='player.school.name', read_only=True, default='')
    group_type_display = serializers.CharField(source='get_group_type_display', read_only=True)

    class Meta:
        model = SelectionScore
        fields = ['id', 'player', 'player_name', 'player_team', 'player_school', 'group_type',
                  'group_type_display', 'technical', 'physical', 'total', 'status', 'created_at']
        # 审核状态与总分只由审核动作/服务端维护（BUG-08），通用写入口不得直接改
        read_only_fields = ['status', 'total']

    # 分数边界（BUG-19）：技评/体能各 0–100、一位小数；总分=技评+体能由模型自动求和，
    # 满足字段精度（max_digits=5, decimal_places=1）。正式评分上限如与业务口径不同再调整。
    SCORE_MAX = 100

    def validate(self, attrs):
        for field in ('technical', 'physical'):
            value = attrs.get(field)
            if value is None:
                continue
            if value < 0 or value > self.SCORE_MAX:
                raise serializers.ValidationError({field: f'评分应在 0-{self.SCORE_MAX} 之间'})
        return attrs


class SelectionBestSerializer(serializers.ModelSerializer):
    player_name = serializers.CharField(read_only=True)
    team_name = serializers.CharField(read_only=True)
    group_type_display = serializers.CharField(source='get_group_type_display', read_only=True)

    class Meta:
        model = SelectionBest
        fields = ['id', 'group_type', 'group_type_display', 'player', 'player_name',
                  'team_name', 'total', 'status', 'created_at']
        # 公示状态只走受控公示动作（BUG-08），通用写入口不得直接改
        read_only_fields = ['status']

class UserMaterialSerializer(serializers.ModelSerializer):
    """个人材料台账（BUG-20）：文件在私有存储，输出为受控下载地址而非公开路径"""

    class Meta:
        model = UserMaterial
        fields = ['id', 'scene', 'title', 'created_at']
        read_only_fields = ['created_at']

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data['file'] = f'/api/portal/my-materials/{instance.pk}/download/'
        return data


class PlayerMatchStatSerializer(serializers.ModelSerializer):
    """球员比赛技术统计：嵌套比赛信息（对阵/比分/赛事/时间）"""

    player_name = serializers.CharField(source='player.name', read_only=True)
    team_name = serializers.CharField(source='team.name', read_only=True, default='—')
    match_info = serializers.SerializerMethodField()

    class Meta:
        model = PlayerMatchStat
        fields = ['id', 'match', 'player', 'player_name', 'team', 'team_name', 'match_info',
                  'goals', 'assists', 'yellow_cards', 'red_cards', 'fouls', 'minutes', 'remark',
                  'created_at', 'updated_at']
        read_only_fields = ['team']

    def validate(self, attrs):
        # 业务约定：单场黄牌最多 3 张、红牌最多 1 张。
        validate_participant(attrs, self.instance)
        minutes = attrs.get('minutes')
        if minutes is not None and not 0 <= minutes <= 120:
            raise serializers.ValidationError({'minutes': '上场时间应在 0-120 分钟之间'})
        for field, label, maximum in (('goals', '进球', 99), ('assists', '助攻', 99),
                                      ('yellow_cards', '黄牌', 3), ('red_cards', '红牌', 1), ('fouls', '犯规', 99)):
            v = attrs.get(field)
            if v is not None and not 0 <= v <= maximum:
                raise serializers.ValidationError({field: f'{label}数应在 0-{maximum} 之间'})
        return attrs

    def get_match_info(self, obj) -> dict:
        m = obj.match
        score = ''
        result = getattr(m, 'result', None)
        if result and result.is_published:
            score = f'{result.home_score}:{result.away_score}'
        return {
            'time': m.match_time.strftime('%Y-%m-%d %H:%M'),
            'tournament': m.tournament_name or (m.tournament.name if m.tournament else ''),
            'home': m.home_team.name,
            'away': m.away_team.name,
            'score': score,
            'status_display': m.get_status_display(),
        }
