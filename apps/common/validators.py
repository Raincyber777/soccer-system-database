"""业务身份信息校验（注册、人员维护共用）。"""
import re
from datetime import date

from django.utils import timezone
from rest_framework.exceptions import ValidationError


def validate_id_card(value):
    value = value.strip().upper()
    if not re.fullmatch(r'[1-9]\d{16}[0-9X]', value):
        raise ValidationError('身份证号必须为 18 位，末位可为 X')
    try:
        birthday = date(int(value[6:10]), int(value[10:12]), int(value[12:14]))
    except ValueError:
        raise ValidationError('身份证号中的出生日期无效')
    if birthday > timezone.now().date():
        raise ValidationError('身份证号中的出生日期不能晚于今天')
    weights = (7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2)
    checksum = '10X98765432'[sum(int(n) * w for n, w in zip(value[:17], weights)) % 11]
    if value[-1] != checksum:
        raise ValidationError('身份证号校验码不正确')
    return value


def validate_identity(attrs, instance=None):
    if not {'id_card', 'birth_date'} & attrs.keys():
        return attrs
    raw = attrs.get('id_card', getattr(instance, 'id_card', ''))
    if not raw:
        return attrs
    try:
        value = validate_id_card(raw)
    except ValidationError as exc:
        raise ValidationError({'id_card': exc.detail})
    if 'id_card' in attrs:
        attrs['id_card'] = value
    birthday = attrs.get('birth_date', getattr(instance, 'birth_date', None))
    if birthday and birthday.strftime('%Y%m%d') != value[6:14]:
        raise ValidationError({'birth_date': '出生日期必须与身份证号中的出生日期一致'})
    return attrs
