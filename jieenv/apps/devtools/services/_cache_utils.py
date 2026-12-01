from datetime import datetime

CACHE_TTL_48H = 172800


def is_cache_expired(cached_at: str, ttl_seconds: int = CACHE_TTL_48H) -> bool:
    try:
        cached_time = datetime.strptime(cached_at, '%Y-%m-%d %H:%M:%S')
        elapsed = (datetime.now() - cached_time).total_seconds()
        return elapsed > ttl_seconds
    except (ValueError, TypeError):
        return True