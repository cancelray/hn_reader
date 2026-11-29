import asyncio
from collections.abc import Sequence
from json import JSONDecodeError
from typing import Any

import httpx

from hn_reader import Config
from hn_reader.exceptions import (
    HnException,
    HnJSONError,
    HnNetworkError,
    HnRemoteProtocolError,
    HnServerError,
    HnTimeoutError,
)
from hn_reader.models import Comment, Feed, Story

from .base_provider import BaseProvider


class HttpxProvider(BaseProvider):
    def __init__(self, config: Config) -> None:
        self.config = config
        self._timeout_retries = self.config.timeout_retries.copy()
        self._max_attempts = len(self._timeout_retries) + 1

        self.client = httpx.AsyncClient(
            base_url=self.config.base_url,
            timeout=httpx.Timeout(
                timeout=self.config.timeout, connect=self.config.connect
            ),
            limits=httpx.Limits(max_connections=self.config.max_connection),
            headers={
                'User-Agent': self.config.user_agent,
                'Accept': 'application/json',
            },
        )

    async def close_client(self) -> None:
        if self.client:
            await self.client.aclose()

    async def _get_data(
        self, endpoint: str = '', target_id: int | None = None
    ) -> Any | None:
        for attempt in range(self._max_attempts):
            try:
                if endpoint:
                    response = await self.client.get(f'{endpoint}.json')
                else:
                    response = await self.client.get(f'/item/{target_id}.json')

                response.raise_for_status()

                try:
                    data = response.json()
                    return data
                except JSONDecodeError as e:
                    raise HnJSONError(
                        'Не удалось загрузить данные. Попробуйте повторить попытку позже',
                        None,
                    ) from e

            except httpx.TimeoutException:
                last_exc = HnTimeoutError(
                    'Время ожидания истекло. Не удалось загрузить данные. Проверьте подключение к интернету и нажмите r для повторной загрузки.',
                    None,
                )
            except httpx.NetworkError:
                last_exc = HnNetworkError(
                    'Ошибка сети. Не удалось связаться с сервером. Проверьте подключение к интернету и нажмите r для повторной загрузки',
                    None,
                )
            except httpx.HTTPStatusError as e:
                last_exc = HnServerError(
                    'Не удалось загрузить данные. Нажмите r для повторной загрузки или повторить попытку позже',
                    e.response.status_code,
                )
            except httpx.RemoteProtocolError:
                last_exc = HnRemoteProtocolError(
                    'Не удалось получить ответ от сервера. Попробуйте повторить запрос чуть позже',
                    None,
                )
            except httpx.HTTPError:
                last_exc = HnException(
                    'Произошла ошибка, попробуйте повторить запрос позже', None
                )

            if attempt < len(self._timeout_retries):
                await asyncio.sleep(self._timeout_retries[attempt])
            else:
                raise last_exc

    async def fetch_feed_ids(self, feed: Feed) -> list[int]:
        ids = await self._get_data(endpoint=feed.endpoint)

        if ids:
            return [int(id) for id in ids]

        return []

    async def fetch_story(self, story_id: int) -> Story | None:
        story_data = await self._get_data(target_id=story_id)

        if story_data:
            return Story.from_api(story_data)

        return None

    async def _fetch_comment(self, comment_id: int) -> Comment | None:
        comment_data = await self._get_data(target_id=comment_id)

        if comment_data:
            return Comment.from_api(comment_data)

        return None

    async def fetch_comments(self, ids: Sequence[int]) -> list[Comment]:
        try:
            tasks = [self._fetch_comment(id) for id in ids]

            comments = await asyncio.gather(*tasks)

            return [comment for comment in comments if comment is not None]
        except httpx.TimeoutException as e:
            raise HnTimeoutError(
                'Время ожидания истекло. Не удалось загрузить данные. Проверьте подключение к интернету и нажмите r для повторной загрузки.',
                None,
            ) from e
        except httpx.NetworkError as e:
            raise HnNetworkError(
                'Ошибка сети. Не удалось связаться с сервером. Проверьте подключение к интернету и нажмите r для повторной загрузки',
                None,
            ) from e
        except httpx.HTTPStatusError as e:
            raise HnServerError(
                'Не удалось загрузить данные. Нажмите r для повторной загрузки или повторить попытку позже',
                e.response.status_code,
            ) from e
        except httpx.RemoteProtocolError as e:
            raise HnRemoteProtocolError(
                'Не удалось получить ответ от сервера. Попробуйте повторить запрос чуть позже',
                None,
            ) from e
        except httpx.HTTPError as e:
            raise HnException(
                'Произошла ошибка, попробуйте повторить запрос позже', None
            ) from e
