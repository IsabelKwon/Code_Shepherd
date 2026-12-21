"""External document crawler — stub that extracts text from a URL."""

import httpx


async def fetch_text(url: str) -> str:
    """Extracts raw text from a URL (stub — HTML parsing not implemented)."""
    # TODO: extract the body with BeautifulSoup or trafilatura
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(url)
        response.raise_for_status()
    return response.text
