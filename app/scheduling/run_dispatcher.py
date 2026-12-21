"""Run the dispatcher loop:  python -m app.scheduling.run_dispatcher

Needed when CELERY_TASK_ALWAYS_EAGER=false (real Redis + worker). Run
exactly ONE of these: the token buckets live in its memory.
"""
import logging

from app.core.config import settings
from app.scheduling.dispatcher import get_dispatcher, run_dispatcher


def main() -> None:
    logging.basicConfig(level=settings.log_level)
    logging.getLogger(__name__).info(
        "Dispatcher started: every %.2fs, max %d in flight",
        settings.dispatch_interval, settings.dispatch_max_in_flight,
    )
    try:
        run_dispatcher(get_dispatcher(), interval=settings.dispatch_interval)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
