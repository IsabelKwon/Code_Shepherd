from __future__ import annotations

import os

import httpx

_YOUTUBE_SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"


async def search_one(query: str) -> dict | None:
    """Returns the top result for a query from the YouTube Data API v3.

    Returns None if the YOUTUBE_API_KEY environment variable is missing.
    """
    api_key = os.getenv("YOUTUBE_API_KEY")
    if not api_key:
        return None

    params = {
        "key": api_key,
        "q": query,
        "part": "snippet",
        "type": "video",
        "maxResults": 1,
        "relevanceLanguage": "ko",
    }

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(_YOUTUBE_SEARCH_URL, params=params)
        resp.raise_for_status()
        data = resp.json()

    items = data.get("items", [])
    if not items:
        return None

    item = items[0]
    video_id = item["id"]["videoId"]
    snippet = item["snippet"]
    thumbnail = (
        snippet.get("thumbnails", {}).get("medium", {}).get("url")
        or snippet.get("thumbnails", {}).get("default", {}).get("url")
    )

    return {
        "title": snippet.get("title", ""),
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "thumbnail": thumbnail,
        "channel_title": snippet.get("channelTitle"),
    }
