"""Federated dispatch library (crawl-platform).

Owns the central control tables in the same schema as crawl_runs
(fd_open_data @ central PG, public schema):

- crawl_sites      — run-site registry (seeded from fd_industry_data/sites.yaml)
- pending_runs     — pull-based exception triggers; dispatchers claim atomically
- crawl_runs.cancel_requested — graceful-cancel flag checked by the runner

`queue_run` is the single insert path for exception runs (trigger-now,
backfill, temporary override): it validates the site against the registry
and rejects sources missing from the caller's inventory. Reporting
failures never break the crawl; queue failures raise to the caller.
"""
from __future__ import annotations

import logging
import os
import sys
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

logger = logging.getLogger(__name__)

from .sites import DEFAULT_SITE, load_sites

SCHEMA_DDL = """
CREATE TABLE IF NOT EXISTS crawl_sites (
    id           text PRIMARY KEY,
    description  text NOT NULL DEFAULT '',
    kind         text NOT NULL DEFAULT 'docker',
    enabled      boolean NOT NULL DEFAULT true,
    last_seen_at timestamptz,
    created_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS pending_runs (
    id           bigserial PRIMARY KEY,
    source       text NOT NULL,
    site         text NOT NULL DEFAULT 'tencent'
                 REFERENCES crawl_sites (id),
    params       jsonb NOT NULL DEFAULT '{}'::jsonb,
    requested_by text NOT NULL DEFAULT 'console',
    status       text NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'claimed', 'done',
                                   'failed', 'cancelled')),
    claimed_by   text,
    claimed_at   timestamptz,
    lease_until  timestamptz,
    attempts     integer NOT NULL DEFAULT 0,
    max_attempts integer NOT NULL DEFAULT 2,
    run_id       bigint,
    error_head   text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    finished_at  timestamptz
);
CREATE INDEX IF NOT EXISTS pending_runs_site_idx
    ON pending_runs (site, status, created_at);

ALTER TABLE crawl_runs ADD COLUMN IF NOT EXISTS cancel_requested timestamptz;
ALTER TABLE crawl_runs ADD COLUMN IF NOT EXISTS pending_run_id bigint;
ALTER TABLE crawl_runs ALTER COLUMN finished_at DROP NOT NULL;
-- 运行结局（harden-crawl-delivery 1.6）：与 status 并存而不是替换它。status 描述
-- 执行面（running/success/failed/partial/cancelled，dashboards 与巡检都在读），
-- outcome 描述交付面（ok / ok_empty / blocked-config / failed）。历史行为 NULL，
-- 读取侧按 coalesce(outcome, status 派生) 解释，所以加列不改变任何既有查询。
ALTER TABLE crawl_runs ADD COLUMN IF NOT EXISTS outcome text;
ALTER TABLE crawl_runs ADD COLUMN IF NOT EXISTS error_class text;
ALTER TABLE crawl_runs ADD COLUMN IF NOT EXISTS parse_error text;
-- Per-source timezone for `schedule` (NULL = UTC, the historical default the
-- whole fleet is calibrated to). A source that must run in the operator's
-- night (e.g. a login-gated source whose session only survives a few hours
-- after a human re-login) sets schedule_tz='Asia/Shanghai'; changing the
-- global semantics instead would shift every existing schedule at once.
ALTER TABLE crawl_sources ADD COLUMN IF NOT EXISTS schedule_tz text;

CREATE TABLE IF NOT EXISTS crawl_sources (
    source     text PRIMARY KEY,
    site       text REFERENCES crawl_sites (id),
    schedule   text,
    enabled    boolean NOT NULL DEFAULT true,
    last_commit text,
    updated_at timestamptz NOT NULL DEFAULT now()
);
"""

SEED_SITE = """
INSERT INTO crawl_sites (id, description, kind)
VALUES (%s, %s, %s)
ON CONFLICT (id) DO UPDATE SET
    description = EXCLUDED.description,
    kind = EXCLUDED.kind;
"""


def connect(url: str | None = None):
    """psycopg2 connection to the central ops DB (FD_CRAWL_DB_URL by default)."""
    import psycopg2

    url = url or os.environ.get("FD_CRAWL_DB_URL", "")
    url = url.replace("postgresql+psycopg2://", "postgresql://")
    if not url:
        raise RuntimeError("FD_CRAWL_DB_URL not set")
    return psycopg2.connect(url, connect_timeout=8)


def ensure_schema(conn) -> None:
    """Idempotent DDL + seed sites from the packaged registry (same style as writer)."""
    if os.environ.get("FD_SCHEMA_MANAGED", "") == "1":
        return  # deploy-managed schema; the runtime role has DML rights only
    sites = [
        (s["id"], s.get("description", ""), s.get("kind", "docker"))
        for s in load_sites().values()
    ]
    with conn, conn.cursor() as cur:
        cur.execute(SCHEMA_DDL)
        for row in sorted(sites):
            cur.execute(SEED_SITE, row)


def queue_run(conn, source: str, *, site: str = DEFAULT_SITE,
              params: dict[str, Any] | None = None,
              requested_by: str = "console",
              known_sources: Iterable[str] | None = None) -> int:
    """Insert one pending exception run; returns its id.

    Single insert path for every trigger source (console, MCP, dispatcher
    helpers). Rejects unregistered sites (registry + FK) and sources that
    are missing from the caller's inventory when one is provided.
    """
    sites = load_sites()
    if site not in sites:
        raise ValueError(
            f"site {site!r} is not registered; known sites: "
            + ", ".join(sorted(sites))
        )
    if known_sources is not None and source not in known_sources:
        raise ValueError(f"source {source!r} is not registered in the source inventory")

    import json

    with conn, conn.cursor() as cur:
        cur.execute(
            """INSERT INTO pending_runs (source, site, params, requested_by)
               VALUES (%s, %s, %s, %s) RETURNING id""",
            (source, site, json.dumps(params or {}, ensure_ascii=False), requested_by),
        )
        return cur.fetchone()[0]


def claim_next(conn, site: str, claimed_by: str, lease_seconds: int = 1800):
    """Atomically claim the oldest pending row for a site; None when idle.

    Uses FOR UPDATE SKIP LOCKED so concurrent dispatchers of the same site
    never claim the same row; attempts increments on every claim so
    expire_leases can cap retries. Unregistered site ids are refused loudly
    (same contract as queue_run) instead of silently returning idle.
    """
    sites = load_sites()
    if site not in sites:
        raise ValueError(
            f"site {site!r} is not registered; known sites: "
            + ", ".join(sorted(sites))
        )
    with conn, conn.cursor() as cur:
        cur.execute(
            """
            WITH next AS (
                SELECT id FROM pending_runs
                WHERE site = %s AND status = 'pending'
                ORDER BY created_at, id
                FOR UPDATE SKIP LOCKED
                LIMIT 1
            )
            UPDATE pending_runs p
            SET status = 'claimed', claimed_by = %s, claimed_at = now(),
                lease_until = now() + make_interval(secs => %s),
                attempts = p.attempts + 1
            FROM next
            WHERE p.id = next.id
            RETURNING p.id, p.source, p.params, p.attempts, p.max_attempts
            """,
            (site, claimed_by, lease_seconds),
        )
        row = cur.fetchone()
        if row is None:
            return None
        return {"id": row[0], "source": row[1], "params": row[2] or {},
                "attempts": row[3], "max_attempts": row[4]}


def expire_leases(conn) -> int:
    """Requeue claimed rows whose lease lapsed; fail them past max_attempts."""
    with conn, conn.cursor() as cur:
        cur.execute(
            """
            UPDATE pending_runs
            SET status = CASE WHEN attempts >= max_attempts THEN 'failed' ELSE 'pending' END,
                error_head = CASE WHEN attempts >= max_attempts
                             THEN 'lease expired; attempts exhausted'
                             ELSE 'lease expired; requeued' END,
                lease_until = NULL, claimed_by = NULL, claimed_at = NULL
            WHERE status = 'claimed' AND lease_until < now()
            """
        )
        return cur.rowcount


def finish_pending(conn, pending_id: int, *, run_id: int | None, status: str,
                   error_head: str | None = None) -> None:
    """Close a claimed row: done/failed/cancelled per the run outcome."""
    with conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE pending_runs
               SET status = %s, run_id = %s, finished_at = now(), error_head = %s
               WHERE id = %s""",
            (status, run_id, error_head, pending_id),
        )


def orphaned_run_candidates(conn, *, grace_seconds: int,
                            default_timeout_seconds: int,
                            site: str | None = None) -> list[dict]:
    """Running crawl_runs rows of **this site** older than their declared budget.

    A row is a *candidate* only on age: the caller must additionally confirm
    the cluster has no active Job for the source before reaping. The budget
    comes from the source's own declaration (``crawl_sources.timeout_seconds``,
    federated members) because a 8-hour backfill is legitimately still running
    at minute 30; ``default_timeout_seconds`` covers sources with no
    declaration. ``grace_seconds`` absorbs Job startup latency and schedule
    jitter on top.

    Age alone never justifies reaping — the 2026-10-14 orphan (run #2033) was
    a row whose Job had already Failed while its poller died, and the fix must
    not kill a genuinely live run whose executor simply has a long budget.

    ``site`` 是**作用域，不是可选优化**：回收的判据是「本集群里没有它的活动
    Job」，而一个进程只看得见自己那个集群、自己那个命名空间的 Job。中央库是所有
    站点共写的（`FD_CRAWL_DB_URL`）：tencent 的 dispatcher 与 xinru 的
    dispatcher（`k8s/xinru-dispatcher.yaml`，`FD_DISPATCH_SITE=xinru-server1`、
    命名空间 `scraw`）各写各的行 ⇒ 不过滤站点时，tencent 会拿自己集群的 Job 表去
    判 xinru 的行，**那边正在跑的 Job 它永远看不见，活得好好的一行会被当孤儿回收**。
    所以「判不出自己站点」时**不猜**：`site` 缺省返回空列表（回收是破坏性动作，
    异常时必须退回「什么都不做」），绝不退化成「所有站点」。
    """
    if not site:
        return []
    with conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT r.id, r.source, r.started_at,
                   coalesce(s.timeout_seconds, %s) AS budget
            FROM crawl_runs r
            LEFT JOIN crawl_sources s ON s.source = r.source
            LEFT JOIN pending_runs p ON p.id = r.pending_run_id
            WHERE r.status = 'running'
              AND coalesce(p.site, s.site, %s) = %s
              AND r.started_at < now()
                  - make_interval(secs => coalesce(s.timeout_seconds, %s)
                                          + %s)
            ORDER BY r.started_at
            """,
            (default_timeout_seconds, DEFAULT_SITE, site,
             default_timeout_seconds, grace_seconds),
        )
        return [{"id": row[0], "source": row[1], "started_at": row[2],
                 "budget": row[3]} for row in cur.fetchall()]


def running_counts_by_site(conn) -> dict:
    """运行中的 crawl_runs 按拥有它的站点分组（只读，纯诊断）。

    为什么需要它：回收判据是「本集群里没有它的活动 Job」，而 `list_jobs()` 只看得见
    自己那个集群 ⇒ 一个 dispatcher 只能判**自己站点**的行（见
    `orphaned_run_candidates`）。可是中央库里有站点的执行者根本不是 k8s：

    - `zihan`（`VM-0-2-ubuntu-dispatch`）、`xinru-server2`（`VM-0-13-debian-dispatch`）、
      `nbs-workers` —— 宿主 worker 自己 claim 自己跑，**不起 Job**；
    - 2026-11-15 只读实测：`pending_runs` 三个 docker 站点合计 129 行，`crawl_runs`
      里它们也有 success 记录 ⇒ 不是空站点。

    于是站点收窄之后，这些站点的 running 行**没有任何回收器覆盖**：worker 崩了，
    行就永久挂在 running（旧版会被随便哪个 dispatcher 收掉，代价是误杀在跑的）。
    这笔账没法用一个租约判据补齐——`pending_runs.lease_until` 只在 claim 时设一次
    （1800s）、**全程不续期**，所以「租约过期 / pending 不再 claimed」推不出「跑的人
    死了」，按它回收会正好误杀超 30 分钟的正常爬取。

    所以这里只做**可见性**：让每轮 sweep 把「别家站点还有几条 running」念出来。
    少了那一行，「今天没有孤儿」与「这些站点的孤儿根本没人看」在日志里同形。
    """
    with conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT coalesce(p.site, s.site) AS site, count(*)::int
            FROM crawl_runs r
            LEFT JOIN crawl_sources s ON s.source = r.source
            LEFT JOIN pending_runs p ON p.id = r.pending_run_id
            WHERE r.status = 'running'
            GROUP BY 1
            """
        )
        return {row[0]: row[1] for row in cur.fetchall()}


def reap_orphaned_run(conn, run_id: int, *, reason: str) -> bool:
    """Close one orphaned running row as failed; True when this call did it.

    Conditional on ``status='running'`` so a run that closed itself (or was
    cancelled) between the candidate query and this call is never overwritten.
    """
    with conn, conn.cursor() as cur:
        cur.execute(
            """UPDATE crawl_runs
               SET status = 'failed', finished_at = now(), error_head = %s
               WHERE id = %s AND status = 'running'""",
            (reason, run_id),
        )
        return cur.rowcount > 0


def heartbeat_site(conn, site: str) -> None:
    """Touch crawl_sites.last_seen_at so the console can show site staleness."""
    with conn, conn.cursor() as cur:
        cur.execute("UPDATE crawl_sites SET last_seen_at = now() WHERE id = %s", (site,))


# ---------------------------------------------------------------------------
# Schedule-driven enqueue for docker sites. k8s-site sources get their cadence
# from AppSet CronJobs; docker sites have no cluster scheduler, so the local
# dispatcher tick evaluates crawl_sources.schedule itself and queues due runs.
# ---------------------------------------------------------------------------

def _cron_field(field: str, value: int, lo: int, hi: int) -> bool:
    """One 5-field cron field: '*', 'n', '*/s', 'a-b', comma lists of those."""
    if field == "*":
        return True
    for part in field.split(","):
        step = 1
        if "/" in part:
            part, step_s = part.split("/", 1)
            step = int(step_s)
        if part == "*":
            start, end = lo, hi
        elif "-" in part:
            a, b = part.split("-", 1)
            start, end = int(a), int(b)
        else:
            start = end = int(part)
            if step != 1:  # '5/10' == '5-hi/10' in vixie cron
                end = hi
        if start <= value <= end and (value - start) % step == 0:
            return True
    return False


def cron_matches(expr: str, minute: int, hour: int, dom: int, month: int,
                 dow: int) -> bool:
    """Vixie-style match with the standard dom/dow OR rule (either restricted
    field matching satisfies the day)."""
    f = expr.split()
    if len(f) != 5:
        return False
    if not (_cron_field(f[0], minute, 0, 59) and _cron_field(f[1], hour, 0, 23)
            and _cron_field(f[3], month, 1, 12)):
        return False
    dom_f, dow_f = f[2], f[4]
    dom_restricted, dow_restricted = dom_f != "*", dow_f != "*"
    dom_ok = _cron_field(dom_f, dom, 1, 31)
    # Python weekday (Mon=0) -> cron dow (Sun=0)
    dow_ok = _cron_field(dow_f, (dow + 1) % 7, 0, 6)
    if dom_restricted and dow_restricted:
        return dom_ok or dow_ok
    return dom_ok and dow_ok


def _schedule_now(schedule_tz: str | None, now: datetime) -> datetime:
    """``now`` expressed in the source's own schedule timezone.

    ``schedule`` is documented in UTC (the fleet's calibration), but a source
    whose crawl must land in the operator's night — a login-gated source whose
    session only survives a few hours after a human logs in again — declares
    ``schedule_tz`` ('Asia/Shanghai'). An unknown/invalid tz degrades to UTC
    and is logged, never raising: a bad value must not stop the tick.
    """
    if not schedule_tz:
        return now
    try:
        from zoneinfo import ZoneInfo

        return now.astimezone(ZoneInfo(schedule_tz))
    except Exception:  # noqa: BLE001 - unknown tz -> UTC, same as before
        logger.warning("unknown schedule_tz %r; treating schedule as UTC",
                       schedule_tz)
        return now


# ---------------------------------------------------------------------------
# First-crawl backfill window (industry-crawl-gitops: a newly lit source's
# first run SHALL cover the rolling 12 whole months before its lit day).
#
# The lit day (the commit where a manifest's schedule first became non-empty)
# is not queryable on the dispatch side, so the mechanical proxy is "the
# source has no successful crawl_runs row yet": the next due scheduled run IS
# its first crawl and carries the window as run params. The proxy also gives
# the spec's retry semantics for free — a failed first crawl leaves no success
# row, so the next tick re-attaches the window instead of moving on. Sources
# with a success record keep the legacy zero-param path (zero behavior change
# for the existing fleet).
#
# The window travels as pending_runs.params {window_start, window_end}
# (YYYY-MM-DD); dispatcher_cli forwards it on dedicated runner flags and the
# runner surfaces it in crawl_runs.metrics — auditable end to end.
# ---------------------------------------------------------------------------

FIRST_CRAWL_MONTHS = 12


def first_crawl_window(today: date, *,
                       months: int = FIRST_CRAWL_MONTHS) -> dict[str, str]:
    """Backfill window for a first crawl lit on ``today``.

    ``window_end`` = the lit day itself; ``window_start`` = the same date
    ``months`` whole months earlier, truncated to that month's first day
    (whole-month truncation, same month convention as
    observation-time-granularity: a month is identified by its YYYY-MM-01).
    Example: lit 2026-11-06 -> start 2025-11-01 (the 12 whole months
    Nov-2025..Oct-2026 plus the partial current month via end=today).
    """
    total = today.year * 12 + (today.month - 1) - months
    start = date(total // 12, total % 12 + 1, 1)
    return {"window_start": start.isoformat(),
            "window_end": today.isoformat()}


def successful_run_sources(conn, sources: Iterable[str]) -> set[str]:
    """Sources among ``sources`` whose first crawl is complete.

    Complete = a success row that either carried no backfill window or proved
    it covered its window (``metrics.window_covered = true``). A windowed
    success with ``window_covered=false`` (the spider hit the fetch limit and
    was truncated) does NOT complete the first crawl: the clipped months must
    be fetched again, so the source keeps its window.

    Historical windowed rows written before ``window_covered`` existed carry
    no such key; they are treated as legacy no-window successes so established
    sources are not re-backfilled (task 2.5).

    Batch read on the same central schema the writer reports to (dispatch
    owns no separate DB). An error here must not break the tick: callers
    treat it as "everything succeeded" so a telemetry outage degrades to
    the legacy no-window path instead of mislabeling established sources
    as first crawls.
    """
    names = sorted({s for s in sources if s})
    if not names:
        return set()
    try:
        with conn, conn.cursor() as cur:
            # One row per source with a boolean: did ANY success row complete
            # its first crawl? The NOT(...) predicate is the same one the
            # daily reader lists its inverse of; keeping it in one place is
            # what stops "truncated success" from counting as complete.
            cur.execute(
                "SELECT source, bool_or(NOT ("
                "  metrics ? 'window_start'"
                "  AND metrics ? 'window_covered'"
                "  AND metrics->>'window_covered' <> 'true')) "
                "FROM crawl_runs "
                "WHERE status = 'success' AND source = ANY(%s) "
                "GROUP BY source", (names,))
            return {r[0] for r in (cur.fetchall() or []) if r[1]}
    except Exception as e:  # noqa: BLE001 - degrade to legacy path, keep the tick alive
        logger.warning("first-crawl success lookup failed (%s); "
                       "treating all candidates as already-crawled", e)
        return set(names)


def enqueue_due(conn, site: str, window_minutes: int = 15) -> list[str]:
    """Queue one run per due scheduled source of a docker site.

    Due = the schedule matched any minute within the grace window AND no
    open/recent run covers it (pending/claimed row, or a crawl_runs row
    newer than the window start). Returns the enqueued source names.
    Queueing happens OUTSIDE the read transaction — queue_run opens its own,
    and psycopg2 forbids re-entering a connection's transaction block.

    The lookback walks EVERY minute, not every 5th (health-threshold-calibration
    2026-10-13): the tick itself only runs on 5-minute boundaries, so stepping
    the window by 5 sampled only minute values congruent to the tick's own —
    a schedule on any other minute (``51 4 * * *``, ``59 4 * * *``,
    ``39 4 * * *``) could never match and those sources silently never ran.
    In production that left inmetals/metal-com/eastmoney-futures/worldsteel
    without telemetry since 2026-10-02, which the health inspector then read
    as "insufficient evidence" and re-ticketed daily.

    The schedule is matched in the source's own timezone (``schedule_tz``,
    default UTC).

    A due source with no successful crawl_runs row is on its FIRST crawl
    (the lit-day criterion — see successful_run_sources): its run params
    carry the 12-whole-month backfill window so the executor fetches the
    window instead of an unscoped slice. Sources with a success record are
    queued exactly as before (no params — the existing fleet's path is
    untouched).
    """
    now = datetime.now(timezone.utc)
    due: list[str] = []
    with conn, conn.cursor() as cur:
        cur.execute(
            "SELECT source, schedule, schedule_tz FROM crawl_sources "
            "WHERE site = %s AND enabled AND schedule IS NOT NULL", (site,))
        candidates = cur.fetchall() or []
        open_rows: dict[str, int] = {}
        cur.execute(
            "SELECT source, count(*) FROM pending_runs "
            "WHERE site = %s AND status IN ('pending', 'claimed') "
            "GROUP BY source", (site,))
        open_rows = dict(cur.fetchall() or [])
        cur.execute(
            "SELECT source, max(started_at) FROM crawl_runs "
            "WHERE started_at > %s GROUP BY source",
            (now - timedelta(minutes=window_minutes),))
        recent = dict(cur.fetchall() or [])
    for source, schedule, schedule_tz in candidates:
        local = _schedule_now(schedule_tz, now)
        hit = False
        for back in range(0, window_minutes + 1):
            t = local - timedelta(minutes=back)
            if cron_matches(schedule, t.minute, t.hour, t.day, t.month,
                            t.weekday()):
                hit = True
                break
        if not hit:
            continue
        if open_rows.get(source, 0) > 0:
            continue
        if source in recent:
            continue
        due.append(source)
    enqueued: list[str] = []
    # First-crawl detection runs OUTSIDE the read transaction above (same
    # reason the queueing does) and only when something is due, so a quiet
    # tick costs no extra query.
    first: set[str] = set()
    if due:
        # Bind once: inside the comprehension the call would re-run per
        # element (N queries per tick, and a re-read can disagree).
        succeeded = successful_run_sources(conn, due)
        first = {s for s in due if s not in succeeded}
    window = first_crawl_window(now.date())
    for source in due:
        queue_run(conn, source, site=site,
                  params=window if source in first else None,
                  requested_by="schedule-tick",
                  known_sources=None)
        enqueued.append(source)
    return enqueued


def enqueue_for_auth_profile(conn, auth_profile: str) -> list[str]:
    """Queue one run for every runnable source of an auth_profile (login-complete).

    A completed human login flips the identity to active, but the next schedule
    tick may be hours away — long past the short-lived session's expiry
    (rmfyalk: a few hours). The login station therefore triggers the run that
    the login was made for: every enabled, non-frozen source bound to this
    auth_profile gets one pending run, unless a run is already open
    (pending/claimed row or a crawl_runs row still 'running').

    Runnable mirrors the dispatcher's own routing: federated rows need a
    runner_command, platform rows need a last_commit (a never-synced platform
    source has no crawlable content). Sources without a site are skipped
    (nothing could execute them).

    Per-source failures never abort the rest: a bad row is reported to stderr
    and the remaining sources are still queued. Returns the enqueued names.
    """
    with conn, conn.cursor() as cur:
        cur.execute(
            """SELECT source, site, kind, runner_command, last_commit
               FROM crawl_sources
               WHERE auth_profile = %s AND enabled AND site IS NOT NULL
                 AND frozen_reason IS NULL
                 AND ((kind = 'federated' AND runner_command IS NOT NULL)
                      OR (kind = 'platform' AND last_commit IS NOT NULL))""",
            (auth_profile,),
        )
        candidates = cur.fetchall() or []

    enqueued: list[str] = []
    for source, site, kind, runner_command, last_commit in candidates:
        # The SQL predicate above is the cheap prefilter; the same runnability
        # rule is re-asserted here (one readable gate for the enqueue path).
        if not ((kind == "federated" and runner_command is not None)
                or (kind == "platform" and last_commit is not None)):
            continue
        try:
            with conn, conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM pending_runs WHERE source=%s "
                    "AND status IN ('pending','claimed') LIMIT 1", (source,))
                if cur.fetchone() is not None:
                    continue
                cur.execute(
                    "SELECT 1 FROM crawl_runs WHERE source=%s "
                    "AND status='running' LIMIT 1", (source,))
                if cur.fetchone() is not None:
                    continue
            queue_run(conn, source, site=site, requested_by="login-complete",
                      known_sources=None)
            enqueued.append(source)
        except Exception as e:  # noqa: BLE001 - one bad row must not stop the rest
            print(f"fd-dispatch: login-trigger enqueue failed for {source!r} "
                  f"(auth_profile {auth_profile!r}): {e}", file=sys.stderr)
    return enqueued


def _resolved_schedule_tz(data: dict, site: str) -> str:
    """Effective schedule timezone for a manifest, always written explicitly.

    harden-crawl-delivery D1: ``crawl_sources.schedule_tz`` must never be NULL,
    because NULL means UTC to ``enqueue_due`` while a k8s CronJob evaluates the
    same cron in the controller's local time. Writing the value the source is
    **already executing under** keeps the migration behavior-neutral:

    - k8s sites render a CronJob whose chart default is Asia/Shanghai;
    - docker sites are matched by ``enqueue_due``, whose missing-value default
      is UTC.

    A manifest-declared ``schedule_tz`` wins over both.
    """
    declared = data.get("schedule_tz")
    if isinstance(declared, str) and declared.strip():
        return declared.strip()
    kind = (load_sites().get(site) or {}).get("kind", "k8s")
    return "UTC" if kind == "docker" else "Asia/Shanghai"


def sync_sources(conn, content_dir: str) -> int:
    """Upsert the platform source inventory from the checked-out manifests.

    The console cannot read the content repo; the dispatcher (which always
    has a fresh checkout) mirrors spiders/*/manifest.yaml into crawl_sources
    so the platform keeps its pull-only shape: every view is DB-derived.
    Federated members (kind='federated', maintained by the registration
    seed, not by any manifest) are skipped: manifest sync only owns
    platform rows and must never overwrite or drop a registered federated
    row (legal-line-federation 1.3). Returns the number of rows synced.
    """
    import yaml
    from pathlib import Path

    rows = []
    for m in sorted(Path(content_dir).glob("*/manifest.yaml")):
        try:
            data = yaml.safe_load(m.read_text()) or {}
        except yaml.YAMLError:
            continue
        if not isinstance(data, dict) or not data.get("name"):
            continue
        site = data.get("site") or DEFAULT_SITE
        # `parked: true` 必须等价于 enabled=false（harden-crawl-delivery 7.5 实测）：
        # 只写 parked 而不写 enabled 的源（如 wfp-food-price）此前被同步成
        # enabled=t、schedule=NULL —— 跑不起来却仍"启用"，是巡检看不出的矛盾态。
        enabled = data.get("enabled")
        if enabled is None:
            enabled = not (data.get("parked") is True)
        rows.append((str(data["name"]), site, data.get("schedule") or None,
                     bool(enabled),
                     (data.get("auth_profile") or None),
                     _resolved_schedule_tz(data, site)))
    commit = ""
    commit_file = os.environ.get("FD_CONTENT_COMMIT", "")
    if commit_file and os.path.isfile(commit_file):
        try:
            commit = open(commit_file).read().strip()[:12]
        except OSError:
            pass
    synced = 0
    with conn, conn.cursor() as cur:
        for source, site, schedule, enabled, auth_profile, schedule_tz in rows:
            cur.execute("SELECT kind FROM crawl_sources WHERE source=%s", (source,))
            found = cur.fetchone()
            if found and found[0] == "federated":
                continue  # registered federated member: not manifest-owned
            cur.execute(
                """INSERT INTO crawl_sources (source, site, schedule, enabled,
                     auth_profile, last_commit, schedule_tz)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (source) DO UPDATE SET
                     site = EXCLUDED.site, schedule = EXCLUDED.schedule,
                     enabled = EXCLUDED.enabled,
                     auth_profile = EXCLUDED.auth_profile,
                     schedule_tz = EXCLUDED.schedule_tz,
                     last_commit = CASE WHEN EXCLUDED.last_commit = ''
                                   THEN crawl_sources.last_commit ELSE EXCLUDED.last_commit END,
                     updated_at = now()""",
                (source, site, schedule, enabled, auth_profile, commit, schedule_tz),
            )
            synced += 1
    return synced
