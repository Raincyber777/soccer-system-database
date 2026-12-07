"""历史报名附件迁入私有存储（BUG-01 存量处理）。

用法：
    python manage.py migrate_private_files            # 盘点清单（默认，不动数据）
    python manage.py migrate_private_files --apply    # 复制文件到私有存储并改写字段引用

- 仅处理仍位于旧公开存储（MEDIA_ROOT）下的报名附件；
- --apply 只复制不删除旧文件，旧文件确认无引用后再人工清理；
- 目标库执行前先备份，并在副本上核对清单与差异。
"""
import os

from django.core.management.base import BaseCommand

from apps.portal.models import Registration

FIELDS = ('player_excel', 'photo_zip', 'stamp_file')


class Command(BaseCommand):
    help = '盘点/迁移历史报名附件到私有存储（默认只列清单，--apply 才执行）'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true',
                            help='执行迁移（复制文件到私有存储并更新字段引用）')

    def handle(self, *args, **options):
        from django.conf import settings
        from apps.common.private_storage import private_storage

        apply = options['apply']
        found = migrated = skipped = 0
        for registration in Registration.objects.iterator():
            for field in FIELDS:
                f = getattr(registration, field, None)
                name = getattr(f, 'name', '') or ''
                if not name:
                    continue
                if not name.startswith('registrations/'):
                    skipped += 1
                    self.stdout.write(f'[跳过] 报名#{registration.pk} {field} 非常规路径: {name}')
                    continue
                old_path = os.path.join(settings.MEDIA_ROOT, name)
                if private_storage.exists(name):
                    found += 1
                    self.stdout.write(f'[已在私有存储] 报名#{registration.pk} {field}: {name}')
                    continue
                if not os.path.exists(old_path):
                    self.stdout.write(self.style.WARNING(
                        f'[缺失] 报名#{registration.pk} {field}: 旧文件不存在 {old_path}'))
                    continue
                found += 1
                if not apply:
                    self.stdout.write(f'[待迁移] 报名#{registration.pk} {field}: {name}')
                    continue
                with open(old_path, 'rb') as fh:
                    saved = private_storage.save(name, fh)
                setattr(registration, field, saved)
                registration.save(update_fields=[field])
                migrated += 1
                self.stdout.write(self.style.SUCCESS(
                    f'[已迁移] 报名#{registration.pk} {field} → 私有存储 {saved}（旧文件保留待人工清理）'))
        mode = '执行迁移' if apply else '盘点（未做任何改动，加 --apply 执行迁移）'
        self.stdout.write(self.style.SUCCESS(
            f'完成{mode}：涉及附件 {found} 个，已迁移 {migrated} 个，异常跳过 {skipped} 个。'))
