"""权限类与数据域过滤 helper

角色语义（与前端三端对齐）：
- admin    省级最高管理员：全省数据、终审、账号管理
- province 省级内容发布（保留，暂无前端页面）
- city     市州管理员：按 region_code 隔离本区域
- school/athlete/coach：用户端三种身份
"""
from rest_framework.permissions import SAFE_METHODS, BasePermission


class IsAdminRole(BasePermission):
    """仅省级最高管理员（admin）"""
    message = '仅省级管理员可执行该操作'

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role == 'admin')


class IsStaffRole(BasePermission):
    """市州管理员（city）或省级管理员（admin）——管理端内容维护"""
    message = '仅管理员可执行该操作'

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role in ('admin', 'city'))


class IsStaffOrReadOnly(BasePermission):
    """公开读、管理端（city/admin）写"""
    message = '仅管理员可执行该操作'

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        user = request.user
        return bool(user and user.is_authenticated and user.role in ('admin', 'city'))


class IsStaffOrTeamOwner(BasePermission):
    """公开读；city/admin 可写；school 可写本人球队相关资源（球队/球员/教练）"""

    message = '仅管理员或球队负责人可执行该操作'

    def has_permission(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        user = request.user
        return bool(user and user.is_authenticated and user.role in ('admin', 'city', 'school'))


class IsAuthenticatedRole(BasePermission):
    message = '请先登录'

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)


class IsSchoolAdminRole(BasePermission):
    message = '仅校级管理员可执行此操作'

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.role == 'school_admin')


def apply_region_scope(user, queryset, field='city_code'):
    """数据域过滤：city 只看本区域，admin/其他看全部（列表侧再按需收紧）"""
    if user.is_authenticated and user.role == 'city':
        return queryset.filter(**{field: user.region_code}) if user.region_code else queryset.none()
    return queryset


def check_team_write(user, team):
    """写入关联对象时同样检查目标球队，防止更换外键绕过列表数据域。"""
    from rest_framework.exceptions import PermissionDenied
    if user.role == 'admin':
        return
    if team and user.role == 'city' and user.region_code and team.city_code == user.region_code:
        return
    if team and user.role == 'school' and team.owner_id == user.id:
        return
    raise PermissionDenied('无权维护该球队的数据')


def check_match_write(user, match=None, home=None, away=None):
    """比赛管理统一授权（BUG-05）：admin 全省；city 限参赛双方含本区域球队的比赛。

    供对阵、赛果、进球、判罚、裁判、直播条目、技术统计、计分板配置等子资源统一复用，
    防止各视图各自校验造成部分数据域放行。
    """
    from rest_framework.exceptions import PermissionDenied
    if not (user and user.is_authenticated):
        raise PermissionDenied('请先登录')
    if user.role == 'admin':
        return
    if user.role == 'city':
        teams = [t for t in (home, away) if t is not None]
        if not teams and match is not None:
            teams = [t for t in (match.home_team, match.away_team) if t is not None]
        if user.region_code and teams and any(t.city_code == user.region_code for t in teams):
            return
    raise PermissionDenied('无权管理该场比赛的数据')


def scope_personnel(user, qs, prefix='team__'):
    if not user.is_authenticated:
        return qs
    if user.role == 'city':
        return qs.filter(**{prefix + 'city_code': user.region_code}) if user.region_code else qs.none()
    if user.role == 'school_admin':
        return qs.filter(**{prefix + 'school_id': user.school_id}) if user.school_id else qs.none()
    if user.role == 'school':
        return qs.filter(**{prefix + 'owner_id': user.id})
    return qs
