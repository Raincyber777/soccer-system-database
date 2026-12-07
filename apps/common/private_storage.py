"""私密附件存储：独立于 MEDIA_ROOT 的文件系统存储（BUG-01）。

存放在这里的文件不能通过 /media/ 公开访问，只能经业务视图鉴权后以
受控下载接口（FileResponse + attachment + nosniff）输出。
"""
from django.conf import settings
from django.core.files.storage import FileSystemStorage


class PrivateMediaStorage(FileSystemStorage):
    """私密附件存储：location 指向 settings.PRIVATE_ROOT，base_url 为空防止拼接出公开 URL"""

    def __init__(self):
        super().__init__(location=settings.PRIVATE_ROOT, base_url=None)


private_storage = PrivateMediaStorage()
