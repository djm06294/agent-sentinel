"""python -m app.detector [--once]

AI_ENABLED=true면 AI가 평소 행동과 비교해 판단하고, 아니면 기준값 탐지를 돌린다.
종료 코드: 0 정상, 1 DB 오류(--once 또는 시작 시), 2 설정 오류, 3 AI 호출 실패(--once).
"""
import argparse
import logging
import signal
import sys
import threading

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.detector.ai_cycle import run_ai_once
from app.detector.ai_judge import ClaudeJudge, JudgeMisconfigured
from app.detector.config import DetectorSettings
from app.detector.runner import check_timezone, make_engine, run_ai_forever, run_forever, run_once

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
    engine = make_engine()
    try:
        check_timezone(engine, cfg.detect_timezone)
        if args.once and cfg.ai_enabled:
            result = run_ai_once(engine, cfg, ClaudeJudge(cfg.ai_model))
            logger.info('AI cycle: %s', result.describe())
            return 3 if result.unavailable else 0
        if args.once:
            logger.info('cycle: %s', run_once(engine, cfg).describe())
            return 0
    except JudgeMisconfigured as error:
        logger.error('AI request rejected (%s). Check ANTHROPIC_API_KEY, AI_MODEL and billing', error)
        return 3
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
        (run_ai_forever if cfg.ai_enabled else run_forever)(engine, cfg, stop)
    finally:
        engine.dispose()
    return 0


if __name__ == '__main__':
    sys.exit(main())
