import functools
import logging
import random
import time
from typing import Any, Callable, Type, Tuple

logger = logging.getLogger(__name__)


def safe_float(value: Any) -> float:
    """Convert a value to float, returning 0.0 on failure.

    Args:
        value: Any value to convert (typically str, int, float, or None).

    Returns:
        The float value, or 0.0 if conversion fails.
    """
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def retry_with_backoff(
    retries: int = 5,
    backoff_in_seconds: float = 1.0,
    max_backoff: float = 30.0,
    exceptions: Tuple[Type[Exception], ...] = (Exception,),
) -> Callable:
    """Decorator for exponential backoff on specific exceptions.

    Args:
        retries: Maximum number of retries.
        backoff_in_seconds: Initial backoff time in seconds.
        max_backoff: Maximum backoff time in seconds.
        exceptions: Tuple of exception classes to catch and retry.
    """

    def decorator(func: Callable) -> Callable:
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            x = 0
            while True:
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    # Check if it's a 429 error
                    status_code = getattr(e, "status_code", None)
                    # For requests.exceptions.HTTPError
                    if status_code is None and hasattr(e, "response") and e.response is not None:
                        status_code = e.response.status_code

                    if status_code != 429 and status_code is not None:
                        # If it's a known error but NOT 429, don't retry here
                        # (unless we want to retry on 5xx as well)
                        raise

                    if x == retries:
                        logger.error(f"Execution failed after {retries} retries: {e}")
                        raise

                    # Exponential backoff with jitter
                    sleep_time = min(max_backoff, (backoff_in_seconds * (2**x)))
                    jitter = random.uniform(0, 0.1 * sleep_time)
                    sleep_time += jitter

                    logger.warning(
                        f"Retrying {func.__name__} in {sleep_time:.2f}s due to "
                        f"rate limit (attempt {x + 1}/{retries})"
                    )

                    time.sleep(sleep_time)
                    x += 1

        return wrapper

    return decorator
