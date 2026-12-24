#!/usr/bin/env python3
"""Durable job worker for GemNava CRM.

Run in its own process next to the web server:

    python3 worker.py --db data/gemnava.db --interval 5

The worker claims queued jobs (marketing sends, workflow emails) and retries
failed attempts with backoff until max_attempts is reached. Job state is in the
database, so a crash does not lose work.
"""

import argparse
import os
import signal
import sys
import time

from crm.business import process_jobs
from crm.database import db_connect
from server import DEFAULT_DB, prepare_database

_running = True


def _stop(*_args):
    global _running
    _running = False


def run_once(db_path, limit=20, now=None):
    """Process one batch of due jobs and commit. Return the result list."""
    conn = db_connect(db_path)
    try:
        results = process_jobs(conn, limit=limit, now=now)
        conn.commit()
        return results
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description="Run the GemNava CRM job worker.")
    parser.add_argument("--db", default=os.environ.get("GEMNAVA_DB") or DEFAULT_DB)
    parser.add_argument("--interval", type=float, default=float(os.environ.get("GEMNAVA_WORKER_INTERVAL", "5")))
    parser.add_argument("--once", action="store_true", help="Process due jobs once and exit.")
    args = parser.parse_args()
    if not os.path.exists(args.db):
        prepare_database(args.db)
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    print(f"Worker started for {os.path.abspath(args.db)} (interval {args.interval}s)", flush=True)
    while _running:
        try:
            results = run_once(args.db)
            for item in results:
                print(f"job {item.get('job_id')}: {item.get('status')}" + (f" ({item.get('error')})" if item.get("error") else ""), flush=True)
        except Exception as exc:
            print(f"worker error: {exc}", file=sys.stderr, flush=True)
        if args.once:
            break
        time.sleep(max(0.2, args.interval))
    print("Worker stopped.", flush=True)


if __name__ == "__main__":
    main()
