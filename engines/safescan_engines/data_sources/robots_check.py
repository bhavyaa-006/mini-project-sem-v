from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from safescan_engines.config import settings


_robots_cache: dict[str, RobotFileParser] = {}


def can_fetch_url(url: str, user_agent: str = settings.off_user_agent) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    origin = f"{parsed.scheme}://{parsed.netloc}"
    robots = _robots_cache.get(origin)
    if robots is None:
        robots = RobotFileParser()
        robots.set_url(f"{origin}/robots.txt")
        try:
            with httpx.Client(timeout=settings.http_timeout_seconds) as client:
                response = client.get(f"{origin}/robots.txt")
                response.raise_for_status()
            robots.parse(response.text.splitlines())
        except Exception:
            _robots_cache[origin] = robots
            return False
        _robots_cache[origin] = robots
    try:
        return robots.can_fetch(user_agent, url)
    except Exception:
        return False
