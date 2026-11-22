"""序列化器：输出字段名与前端 src/api/types.ts 严格对齐"""
import re

from rest_framework import serializers

from .models import (
    Banner, BestLineup, BestLineupPlayer, Coach, GoalRecord, Highlight, LiveStream,
    Match, MatchEvent, MatchResult, News, Partner, Penalty, Player, PlayerMatchStat, Policy, Referee,
    Registration, RegistrationPlayer, ReviewLog, SelectionBest, SelectionScore, Team, Tournament,
    TournamentPhoto,
)


class TournamentSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    level_display = serializers.CharField(source='get_level_display', read_only=True)

    class Meta:
        model = Tournament
        fields = ['id', 'name', 'level', 'level_display', 'group_types', 'organizer', 'sign_start_at', 'sign_end_at',
                  'status', 'status_display', 'created_at', 'updated_at']

    def validate(self, attrs):
        # 报名窗口校验：截止必须晚于开始（PATCH 时与现有值合并判断）
        start = attrs.get('sign_start_at') or (self.instance.sign_start_at if self.instance else None)
        end = attrs.get('sign_end_at') or (self.instance.sign_end_at if self.instance else None)
        if start and end and start >= end:
            raise serializers.ValidationError({'sign_end_at': '报名截止时间必须晚于报名开始时间'})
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


class PlayerSerializer(serializers.ModelSerializer):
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


class CoachSerializer(serializers.ModelSerializer):
    team_name = serializers.CharField(read_only=True)
    status_display = serializers.SerializerMethodField()

    class Meta:
        model = Coach
        fields = ['id', 'name', 'gender', 'birth_date', 'id_card', 'phone', 'unit_name', 'years',
                  'cert_level', 'category', 'team', 'team_name', 'intro',
                  'status', 'status_display', 'created_at', 'updated_at']

    def get_status_display(self, obj) -> str:
        return dict(Coach.STATUS_CHOICES).get(obj.status, obj.status)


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


class RegistrationSerializer(RegistrationListSerializer):
    """详情用：附球员名单、附件（FileField 原生可写，支持 multipart 上传）与审核记录"""

    review_logs = ReviewLogSerializer(many=True, read_only=True)
    registration_players = RegistrationPlayerSerializer(many=True, read_only=True)

    class Meta(RegistrationListSerializer.Meta):
        fields = RegistrationListSerializer.Meta.fields + [
            'remark', 'player_excel', 'photo_zip', 'stamp_file',
            'review_logs', 'registration_players', 'updated_at',
        ]


class RegistrationWriteSerializer(serializers.ModelSerializer):
    """球队提交/修改报名"""

    class Meta:
        model = Registration
        fields = ['tournament', 'team', 'group_type', 'leader_name', 'phone', 'player_count',
                  'coach_name', 'remark', 'player_excel', 'photo_zip', 'stamp_file']

    def validate(self, attrs):
        team = attrs.get('team')
        if team and not team.group_type:
            raise serializers.ValidationError({'team': '球队未设置组别，请先完善球队信息'})
        return attrs


class MatchResultSerializer(serializers.ModelSerializer):
    winner_team_name = serializers.CharField(read_only=True)

    class Meta:
        model = MatchResult
        fields = ['id', 'match', 'home_score', 'away_score', 'winner_team', 'winner_team_name',
                  'remark', 'is_published', 'published_at']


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

    def get_result(self, obj):
        """赛果仅对已发布件返回：待发布草稿（含计分板完赛推送）不向公开侧泄露"""
        result = getattr(obj, 'result', None)
        if result is None:
            return None
        user = self.context['request'].user
        if user.is_authenticated and user.role in ('admin', 'city'):
            return MatchResultSerializer(result).data
        return MatchResultSerializer(result).data if result.is_published else None


class GoalRecordSerializer(serializers.ModelSerializer):
    player_name = serializers.CharField(source='player.name', read_only=True)
    team_name = serializers.CharField(source='player.team.name', read_only=True, default='')

    class Meta:
        model = GoalRecord
        fields = ['id', 'match', 'player', 'player_name', 'team_name', 'goals', 'assists',
                  'minute', 'note', 'created_at', 'updated_at']


class PenaltySerializer(serializers.ModelSerializer):
    player_name = serializers.CharField(source='player.name', read_only=True)

    class Meta:
        model = Penalty
        fields = ['id', 'match', 'player', 'player_name', 'type', 'minute', 'reason', 'created_at']


class RefereeSerializer(serializers.ModelSerializer):
    role_display = serializers.CharField(source='get_role_display', read_only=True)

    class Meta:
        model = Referee
        fields = ['id', 'match', 'name', 'role', 'role_display', 'cert_level']


class MatchEventSerializer(serializers.ModelSerializer):
    type_display = serializers.CharField(source='get_type_display', read_only=True)

    class Meta:
        model = MatchEvent
        fields = ['id', 'match', 'minute', 'type', 'type_display', 'content', 'published_at']


class LiveStreamSerializer(serializers.ModelSerializer):
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    match_display = serializers.CharField(source='__str__', read_only=True)

    class Meta:
        model = LiveStream
        fields = ['id', 'match', 'match_display', 'platform', 'url', 'status', 'status_display', 'created_at']


class NewsSerializer(serializers.ModelSerializer):
    category_display = serializers.CharField(read_only=True)
    created_by_name = serializers.CharField(source='created_by.real_name', read_only=True, default='')
    tournament_name = serializers.CharField(source='tournament.name', read_only=True, default='')

    class Meta:
        model = News
        fields = ['id', 'title', 'summary', 'cover', 'content', 'source', 'category',
                  'category_display', 'tournament', 'tournament_name', 'match',
                  'ai_generated', 'is_top', 'is_published', 'published_at', 'view_count',
                  'created_by_name', 'created_at', 'updated_at']


class PolicySerializer(serializers.ModelSerializer):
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
        fields = ['id', 'title', 'tournament_name', 'group_type', 'group_type_display',
                  'formation', 'match', 'match_display', 'description', 'is_published',
                  'published_at', 'players', 'created_at']


class BestLineupWriteSerializer(serializers.ModelSerializer):
    """发布最佳阵容：players 传数组整体替换明细"""

    players = BestLineupPlayerSerializer(many=True, required=False, write_only=True)

    class Meta:
        model = BestLineup
        fields = ['title', 'tournament_name', 'group_type', 'formation', 'match',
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


class SelectionBestSerializer(serializers.ModelSerializer):
    player_name = serializers.CharField(read_only=True)
    team_name = serializers.CharField(read_only=True)
    group_type_display = serializers.CharField(source='get_group_type_display', read_only=True)

    class Meta:
        model = SelectionBest
        fields = ['id', 'group_type', 'group_type_display', 'player', 'player_name',
                  'team_name', 'total', 'status', 'created_at']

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
        # 防呆：上场时间上限 120 分钟（一场比赛含加时），计数类字段 0-99，负数/夸张值直接拒绝
        minutes = attrs.get('minutes')
        if minutes is not None and not 0 <= minutes <= 120:
            raise serializers.ValidationError({'minutes': '上场时间应在 0-120 分钟之间'})
        for field, label in (('goals', '进球'), ('assists', '助攻'), ('yellow_cards', '黄牌'),
                             ('red_cards', '红牌'), ('fouls', '犯规')):
            v = attrs.get(field)
            if v is not None and not 0 <= v <= 99:
                raise serializers.ValidationError({field: f'{label}数应在 0-99 之间'})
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
