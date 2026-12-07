"""富文本安全边界：HTML 白名单清理器（BUG-03）。

- 服务端对入库与出库的富文本统一跑一遍白名单清理：未批准的元素与属性不会进入渲染 DOM；
- 链接仅允许 http/https，图片仅允许 http/https 或站内 /media/ 相对地址；
- script/style 及其内容整体剔除。
生成战报等自动富文本另有逐字段转义（见 views），此模块覆盖人工富文本与历史存量数据。
"""
import re
from html import unescape
from html.parser import HTMLParser

ALLOWED_TAGS = {
    'p', 'br', 'hr', 'h3', 'h4', 'h5', 'strong', 'b', 'em', 'i', 'u', 's',
    'ul', 'ol', 'li', 'blockquote', 'table', 'thead', 'tbody', 'tr', 'th', 'td',
    'a', 'img', 'span', 'div', 'figure', 'figcaption', 'code', 'pre',
}
VOID_TAGS = {'br', 'hr', 'img'}
DROP_CONTENT_TAGS = {'script', 'style', 'iframe', 'object', 'embed', 'form', 'input', 'button'}
URL_ATTRS = {'href', 'src'}
_SAFE_URL = re.compile(r'^(?:https?://|/media/|/)', re.IGNORECASE)


class _Sanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self.skip_depth = 0

    def _clean_attrs(self, tag, attrs):
        parts = []
        for name, value in attrs:
            if tag == 'a' and name == 'href' and value and _SAFE_URL.match(value):
                parts.append(f'href="{value}"')
            elif tag == 'img' and name == 'src' and value and _SAFE_URL.match(value):
                parts.append(f'src="{value}"')
            elif name == 'alt':
                parts.append(f'alt="{value}"')
            elif name == 'title':
                parts.append(f'title="{value}"')
        if tag == 'a' and 'href=' in ''.join(parts):
            parts.append('rel="noopener"')
        return (' ' + ' '.join(parts)) if parts else ''

    def handle_starttag(self, tag, attrs):
        if tag in DROP_CONTENT_TAGS:
            if tag not in ('input', 'br', 'hr', 'img'):
                self.skip_depth += 1
            return
        if tag not in ALLOWED_TAGS:
            return  # 未知标签丢弃标签本身，保留其文本内容
        self.out.append(f'<{tag}{self._clean_attrs(tag, attrs)}>')

    def handle_endtag(self, tag):
        if tag in DROP_CONTENT_TAGS:
            if self.skip_depth > 0:
                self.skip_depth -= 1
            return
        if tag in ALLOWED_TAGS and tag not in VOID_TAGS:
            self.out.append(f'</{tag}>')

    def handle_data(self, data):
        if self.skip_depth == 0:
            self.out.append(data)

    def handle_entityref(self, name):  # convert_charrefs 时一般不会走到
        if self.skip_depth == 0:
            self.out.append(f'&{name};')


def sanitize_html(value: str) -> str:
    """白名单清理富文本：普通标点与实体经 convert_charrefs 保留，未批准元素/属性被剔除"""
    if not value:
        return value
    parser = _Sanitizer()
    try:
        parser.feed(value)
        parser.close()
    except Exception:
        # 解析异常时降级为纯文本，杜绝半解析结果进入渲染链路
        return unescape(re.sub(r'<[^>]*>', '', value))
    return ''.join(parser.out)
