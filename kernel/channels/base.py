"""通道只共享传输资源。绑定由调用方选择，并传给每次投递。"""

import aiohttp

from ..contracts import ChannelAdapter


class BaseChannel(ChannelAdapter):
    def __init__(self, *, session: aiohttp.ClientSession | None = None, logger=None):
        self._session = session
        self._owns_session = session is None
        self._closed = False
        self._logger = logger

    def _pool(self) -> aiohttp.ClientSession:
        if self._closed:
            raise OSError('发送池已关闭')
        if self._session is None:
            # 在运行中的事件循环里首次创建；这段没有 await，并发首发共享同一会话。
            self._session = aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar())
        if self._session.closed:
            raise OSError('发送会话已关闭')
        return self._session

    def _failed(self, stage: str) -> bool:
        if self._logger is not None:
            # 上游异常、响应正文、URL 及请求头都可能含身份信息，只记录固定阶段名。
            self._logger.log('WARNING', 'channels', 'channel.failed', f'通道请求失败（{stage}）')
        return False

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._owns_session and self._session is not None:
            await self._session.close()
