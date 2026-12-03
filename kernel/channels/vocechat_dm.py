"""VoceChat 0.5.41 私聊。每个运行实例注册一个适配器供所有 Bot 共用。"""

import asyncio
import json
import mimetypes

import aiohttp

from ..models import ChannelBinding
from .base import BaseChannel


class VoceChatDMChannel(BaseChannel):
    channel_type = 'vocechat_dm'

    def __init__(self, base_url: str = 'http://127.0.0.1:3000', *, session=None, logger=None):
        super().__init__(session=session, logger=logger)
        # 这是 VoceChat 的发信服务。各 Bot 向 AstrBot 回调的独立 webhook 端口仅用于入站。
        self.base_url = base_url.rstrip('/')

    def register(self, registry) -> None:
        registry.register_channel(self.channel_type, self, label='VoceChat 私聊',
                                  desc='通过角色绑定向用户发送文字和图片', supports_image=True)

    def _identity(self, binding: ChannelBinding) -> tuple[str, str]:
        # 在首个 await 前读取快照。即使等待上传期间绑定被编辑，本次三步仍使用同一身份。
        uid, key = binding.target_id, binding.api_key
        if (not binding.enabled or binding.channel_type != self.channel_type or not key.strip()
                or not uid.isascii() or not uid.isdecimal()):
            raise ValueError('绑定不可用')
        return key, f'/send_to_user/{uid}'

    def _request(self, method, path, key, *, content_type=None, **kwargs):
        headers = {'x-api-key': key}
        if content_type:
            headers['Content-Type'] = content_type
        return self._pool().request(method, self.base_url + '/api/bot' + path, headers=headers,
                                    allow_redirects=False, **kwargs)

    async def send_text(self, binding: ChannelBinding, text: str) -> bool:
        try:
            key, dest = self._identity(binding)
            async with self._request('POST', dest, key, content_type='text/plain', data=text.encode()) as res:
                if 200 <= res.status < 300:
                    return True
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError):
            pass
        return self._failed('发文')

    async def health_check(self, binding: ChannelBinding) -> bool:
        try:
            key, _ = self._identity(binding)
            async with self._request('GET', '/related_users', key) as res:
                if 200 <= res.status < 300:
                    return True
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError):
            pass
        return self._failed('探测')

    async def send_test_handshake(self, binding: ChannelBinding) -> bool:
        return await self.send_text(binding, '索拉里斯世界通道测试')

    async def send_image(self, binding: ChannelBinding, image_bytes: bytes, filename: str, caption: str = '') -> bool:
        stage = '准备图片'
        try:
            key, dest = self._identity(binding)
            mime = mimetypes.guess_type(filename)[0] or 'application/octet-stream'
            async with self._request('POST', '/file/prepare', key,
                                     json={'content_type': mime, 'filename': filename}) as res:
                if not 200 <= res.status < 300:
                    return self._failed(stage)
                if res.content_type == 'text/plain':
                    file_id = (await res.text()).strip()
                else:
                    prepared = await res.json(content_type=None)
                    file_id = prepared.get('file_id') if isinstance(prepared, dict) else prepared
                if not isinstance(file_id, str) or not file_id.strip():
                    return self._failed(stage)

            stage = '上传图片'
            form = aiohttp.FormData()
            form.add_field('file_id', file_id)
            form.add_field('chunk_data', image_bytes, filename=filename, content_type=mime)
            form.add_field('chunk_is_last', 'true')
            async with self._request('POST', '/file/upload', key, data=form) as res:
                if not 200 <= res.status < 300:
                    return self._failed(stage)
                uploaded = await res.json(content_type=None)
                path = uploaded.get('path') if isinstance(uploaded, dict) else uploaded
                if not isinstance(path, str) or not path.strip():
                    return self._failed(stage)

            stage = '发送图片'
            # 最终消息是上传返回的路径 JSON。caption 不单发，避免引入额外投递。
            async with self._request('POST', dest, key, content_type='vocechat/file',
                                     data=json.dumps(uploaded, ensure_ascii=False).encode()) as res:
                if 200 <= res.status < 300:
                    return True
        except (aiohttp.ClientError, OSError, asyncio.TimeoutError, ValueError):
            pass
        return self._failed(stage)
