"""python -m app.detector [--once]

DETECT_METHOD=model(기본)이면 평소 행동을 학습한 모델로, rules면 기준값으로 탐지한다.
종료 코드: 0 정상, 1 DB 오류(--once 또는 시작 시), 2 설정 오류.
"""
import argparse
import logging
import signal
import sys
import threading

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.detector.config import DetectorSettings
from app.detector.model_cycle import run_model_forever, run_model_once
from app.detector.runner import check_timezone, make_engine, run_forever, run_once

logger = logging.getLogger('sentinel.detector')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='python -m app.detector', description='Agent Sentinel 2계층 이상탐지기')
    parser.add_argument('--once', action='store_true', help='한 주기만 실행하고 종료한다')
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')

    try:
        cfg = DetectorSettings()
    except ValidationError as error:
        logger.error('invalid detector settings:\n%s', error)
        return 2
    use_model = cfg.detect_method == 'model'
    engine = make_engine()
    try:
        check_timezone(engine, cfg.detect_timezone)
        if args.once:
            result = run_model_once(engine, cfg) if use_model else run_once(engine, cfg)
            logger.info('cycle: %s', result.describe())
            return 0
    except ValueError as error:
        logger.error('%s', error)
        return 2
    except SQLAlchemyError:
        logger.exception('database error')
        return 1
    finally:
        if args.once:
            engine.dispose()

    stop = threading.Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    try:
        (run_model_forever if use_model else run_forever)(engine, cfg, stop)
    finally:
        engine.dispose()
    return 0


if __name__ == '__main__':
    sys.exit(main())
