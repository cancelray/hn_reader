import asyncio
import time
from collections.abc import AsyncGenerator

from hn_reader.api import BaseProvider
from hn_reader.exceptions import HnException
from hn_reader.models import Comment, Feed, Story

from .base_stories_service import BaseStoriesService


class StoriesService(BaseStoriesService):
    def __init__(self, client: BaseProvider) -> None:
        self.client = client
        self._failed_loads: int = 0
        self._cache: dict[str, tuple[list[Story], float]] = {}
        self._semaphore = asyncio.Semaphore(10)

    @property
    def failed_loads(self) -> int:
        return self._failed_loads

    async def _limited_fetch(self, id: int) -> Story | None:
        async with self._semaphore:
            return await self.client.fetch_story(id)

    async def load_feed(
        self,
        feed: Feed,
        limit: int = 30,
        force: bool = False,
    ) -> AsyncGenerator[Story, None]:
        cache_key = feed.endpoint
        story_resp_list: list[Story] = []

        if cache_key in self._cache and not force:
            data, cache_time_limit = self._cache[cache_key]

            if time.monotonic() < cache_time_limit:
                for story in data:
                    yield story

                return

        if force:
            self._cache.pop(cache_key, None)

        feed_ids = await self.client.fetch_feed_ids(feed)
        target_ids = feed_ids[:limit]

        tasks = [asyncio.create_task(self._limited_fetch(id)) for id in target_ids]

        try:
            self._failed_loads = 0
            
            for task in tasks:
                try:
                    story = await task
                except HnException:
                    continue

                if story:
                    story_resp_list.append(story)
                    yield story
                else:
                    self._failed_loads += 1
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()

        if (len(target_ids) - self._failed_loads) == limit:
            cache_time_limit = time.monotonic() + 60
            self._cache[cache_key] = story_resp_list, cache_time_limit

    async def load_comments(self, story: Story, limit: int) -> list[Comment]:
        comments_ids = story.kids
        target_comments_ids = comments_ids[:limit]

        comments = await self.client.fetch_comments(target_comments_ids)

        return [comment for comment in comments if comment is not None]
