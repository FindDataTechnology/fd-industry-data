#!/usr/bin/env python3
"""Validate spiders/<src>/manifest.yaml against the v2 scheduling contract.

v2 fields are all optional (v1 manifests stay legal):
- schedule: 5-field cron expression; empty/absent = not scheduled
- data_period: data natural cycle (day/month/year/irregular); consumed by the
  health inspector for overdue judgment (add-fleet-lifecycle-adjudication)
- memory_limit / cpu_limit: k8s quantities (defaults applied by the chart)
- enabled: bool; false is read as "parked" by dispatch/inspector, but is NOT honored by the
  GitOps renderer (the appset's `default ""` drops a boolean false), so it may not be combined
  with a live schedule — stop a source with `parked: true` and no schedule instead
- site: registered run-site id (fd_industry_data/sites.yaml); absent = tencent
- schedule_tz: IANA timezone the cron is evaluated in (absent =
  Asia/Shanghai). Rendered into the CronJob's spec.timeZone and mirrored into
  crawl_sources so the dispatcher and the cluster agree; see change
  harden-crawl-delivery D1.

Exit 0 when every manifest is valid; otherwise list per-file violations.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fd_industry_data import manifest_layers as ml  # noqa: E402
from fd_industry_data.sites import load_sites  # noqa: E402

QUANTITY_RE = re.compile(r"^\d+(?:\.\d+)?(?:m|k|M|G|Ki|Mi|Gi)?$")
CRON_FIELD_RE = re.compile(r"^[0-9*/,\-A-Za-z]+$")
# IANA 名形状：Area/Location，允许 UTC 这类单段名与 Etc/GMT+8 这类带符号名。
TZ_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_+\-]*(?:/[A-Za-z0-9_+\-]+)*$")
# 环境变量名形状：大写字母/数字/下划线，不以数字开头（与 shell 一致）。
ENV_NAME_RE = re.compile(r"^[A-Z_][A-Z0-9_]*$")

# data_period 合法值（add-fleet-lifecycle-adjudication 1.1）：数据自然周期四值枚举
DATA_PERIODS = ("day", "month", "year", "irregular")

_TZ_DB: bool | None = None


def _tz_database_available() -> bool:
    """本机是否有可用的 tz 数据库。

    门禁容器只保证 pyyaml（conformance_gate 的注释）；缺 tzdata 时 ZoneInfo
    对**所有**名字都抛 ZoneInfoNotFoundError。那种情况下严格校验会把
    ``Asia/Shanghai`` 误判成非法，所以先探测一次已知有效的名字，
    探不到就退化为只校验形状——「验不了」不等于「非法」。
    """
    global _TZ_DB
    if _TZ_DB is None:
        try:
            ZoneInfo("UTC")
            _TZ_DB = True
        except Exception:
            _TZ_DB = False
    return _TZ_DB


def _check_timezone(val: object) -> str | None:
    if not isinstance(val, str) or not val.strip():
        return "schedule_tz must be a non-empty IANA timezone name when present"
    name = val.strip()
    if not TZ_NAME_RE.match(name):
        return f"schedule_tz {val!r} is not an IANA timezone name (e.g. Asia/Shanghai, UTC)"
    if not _tz_database_available():
        return None
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return f"schedule_tz {val!r} is not a known IANA timezone"
    return None


def _check_cron(expr: str) -> str | None:
    fields = expr.split()
    if len(fields) != 5:
        return f"schedule '{expr}' must have 5 cron fields, got {len(fields)}"
    for f in fields:
        if not CRON_FIELD_RE.match(f):
            return f"schedule '{expr}' has invalid field '{f}'"
    return None


def _check_quantity(name: str, val: str) -> str | None:
    if not isinstance(val, str) or not QUANTITY_RE.match(val):
        return f"{name} {val!r} is not a k8s quantity (e.g. 384Mi, 300m)"
    return None


def validate(manifest_path: Path) -> list[str]:
    errs: list[str] = []
    try:
        data = yaml.safe_load(manifest_path.read_text())
    except yaml.YAMLError as e:
        return [f"{manifest_path}: unparseable YAML: {e}"]
    if not isinstance(data, dict):
        return [f"{manifest_path}: manifest is not a mapping"]

    schedule = data.get("schedule")
    if schedule is not None:
        if not isinstance(schedule, str) or not schedule.strip():
            return [f"{manifest_path}: schedule must be a non-empty cron string when present"]
        if (e := _check_cron(schedule.strip())):
            errs.append(f"{manifest_path}: {e}")

    data_period = data.get("data_period")
    if data_period is not None:
        if not isinstance(data_period, str) or data_period.strip().lower() not in DATA_PERIODS:
            errs.append(
                f"{manifest_path}: data_period {data_period!r} must be one of "
                f"{'/'.join(DATA_PERIODS)}"
            )

    # 有 schedule 且未 parked 的源必须声明 data_period（add-fleet-lifecycle-adjudication 1.4）：
    # 健康巡检依赖它判超期；静默源（schedule 空/缺）与 parked 源豁免
    scheduled = bool(schedule and isinstance(schedule, str) and schedule.strip())
    if scheduled and not data.get("parked") and data_period is None:
        errs.append(
            f"{manifest_path}: scheduled source must declare data_period "
            f"(one of {'/'.join(DATA_PERIODS)}); add it or set parked: true"
        )

    # Blind-spot cadence (cf. scripts/cron_dom_coverage.py): day-of-month 29/30/31
    # does not exist in every month, so a *regular*-cadence source on such a day
    # silently skips months while the health inspector trusts the cadence. An
    # irregular source (the honest shape) is exempt.
    if (
        scheduled
        and isinstance(data_period, str)
        and data_period.strip().lower() in ("day", "month", "year")
    ):
        fields = schedule.split()
        if len(fields) == 5 and fields[2].isdigit() and int(fields[2]) >= 29:
            errs.append(
                f"{manifest_path}: schedule day-of-month {int(fields[2])} does not exist "
                f"in every month, so a {data_period} cadence goes blind in shorter "
                "months; declare data_period: irregular or use a day <= 28"
            )

    for q in ("memory_limit", "cpu_limit"):
        if (v := data.get(q)) is not None and (e := _check_quantity(q, v)):
            errs.append(f"{manifest_path}: {e}")

    # Render-critical numeric/bool fields (the CronJob template reads these
    # directly): a string `limit` or non-bool `parked` misrenders the workload.
    # Bools are ints in Python, so exclude them from the int checks.
    for name in ("limit", "backoff_limit"):
        v = data.get(name)
        if v is None:
            continue
        if not isinstance(v, int) or isinstance(v, bool):
            errs.append(f"{manifest_path}: {name} must be an integer, got {v!r}")
        elif name == "limit" and v <= 0:
            errs.append(f"{manifest_path}: limit must be a positive integer, got {v}")
        elif name == "backoff_limit" and v < 0:
            errs.append(f"{manifest_path}: backoff_limit must be >= 0, got {v}")

    parked = data.get("parked")
    if parked is not None and not isinstance(parked, bool):
        errs.append(f"{manifest_path}: parked must be a bool, got {parked!r}")

    enabled = data.get("enabled")
    if enabled is not None and not isinstance(enabled, bool):
        errs.append(f"{manifest_path}: enabled must be a bool, got {enabled!r}")
    elif enabled is False and scheduled:
        # enabled:false is honored by dispatch/inspector (treated as parked) but NOT by
        # the GitOps renderer: the appset passes `{{ default "" .enabled }}` and sprig's
        # `default` collapses a boolean false to "", so the chart never sees "false" and
        # renders a live CronJob. The two layers then disagree — the source runs while the
        # platform counts it as parked. A scheduled-but-stopped source must use parked:true.
        errs.append(
            f"{manifest_path}: enabled: false with a non-empty schedule is not honored by "
            "the GitOps renderer (default drops the boolean) — the source would run while "
            "the platform treats it as parked; use parked: true and remove the schedule, "
            "or set enabled: true"
        )

    profile = data.get("auth_profile")
    if profile is not None and (not isinstance(profile, str) or not profile.strip()):
        errs.append(f"{manifest_path}: auth_profile must be a non-empty name when present")

    site = data.get("site")
    if site is not None:
        if not isinstance(site, str) or not site.strip():
            errs.append(f"{manifest_path}: site must be a non-empty site id when present")
        elif site.strip() not in (sites := load_sites()):
            errs.append(
                f"{manifest_path}: site {site!r} is not registered "
                f"(known: {', '.join(sorted(sites))}); "
                "register it in fd_industry_data/sites.yaml first"
            )

    # 排期时区（harden-crawl-delivery 1.1）：缺省 Asia/Shanghai，由渲染器写进
    # CronJob 的 spec.timeZone 并镜像到 crawl_sources。允许在点亮前就声明，
    # 因此不要求同时存在 schedule。
    if (tz := data.get("schedule_tz")) is not None and (e := _check_timezone(tz)):
        errs.append(f"{manifest_path}: {e}")

    # 回填窗口（harden-crawl-delivery 3.5）：只对「只取最新 N 条」的源声明。
    # 形如 24m / 2y（月/年，1..120 个月）；经既有 --window-start/--window-end 执行，
    # 不是新的跑批通道。
    if (bw := data.get("backfill_window")) is not None:
        ok = False
        if isinstance(bw, int) and not isinstance(bw, bool):
            ok = 1 <= bw <= 120
        elif isinstance(bw, str):
            import re as _re
            m = _re.match(r"^(\d{1,3})([my])$", bw.strip().lower())
            ok = bool(m) and 1 <= int(m.group(1)) * (12 if m.group(2) == "y" else 1) <= 120
        if not ok:
            errs.append(
                f"{manifest_path}: backfill_window {bw!r} must be months (1-120) "
                "or a string like '24m' / '2y'")

    # 数据期字段（harden-crawl-delivery 3.2）：条目里承载数据期的键名。只支持
    # 顶层键；声明后 runner 会据此记录水位，取不到时降级为 unavailable，不猜路径。
    if (fld := data.get("data_period_field")) is not None:
        if not isinstance(fld, str) or not fld.strip():
            errs.append(f"{manifest_path}: data_period_field must be a non-empty key name")
        elif "." in fld:
            errs.append(
                f"{manifest_path}: data_period_field {fld!r} must be a top-level key "
                "(nested paths are not supported)")

    # 运行配置依赖（harden-crawl-delivery 2.5）：只写名字，不写值。缺失时 runner
    # 预检判 blocked-config，不取数、不进失败率。
    if (req := data.get("requires_env")) is not None:
        if not isinstance(req, list):
            errs.append(f"{manifest_path}: requires_env must be a list of env var names")
        else:
            for name in req:
                if not isinstance(name, str) or not ENV_NAME_RE.match(name.strip()):
                    errs.append(
                        f"{manifest_path}: requires_env entry {name!r} is not an env var name "
                        f"(expected UPPER_SNAKE, e.g. CENSUS_API_KEY)"
                    )

    # ── L1/L2 分层（数据分层契约 v0 §4）────────────────────────────────
    # L1 manifest 只留采集字段：columns / concepts / entities / data_period_field
    # 属于 L2 数据面，拆在同目录的 dataset.yaml（DatasetSpec）与 bindings.yaml
    # （ConceptBinding + entities）。残留即违规，迁移跑 scripts/split_manifest_layers.py。
    leaks = ml.l2_leaks(data)
    if leaks:
        errs.append(
            f"{manifest_path}: L1 manifest must not carry L2 field(s) {', '.join(leaks)} — "
            f"move them to {ml.DATASET_FILE} / {ml.BINDINGS_FILE} "
            "(run scripts/split_manifest_layers.py)")

    errs.extend(validate_l2(manifest_path.parent, manifest=data))
    return errs


def _load_l2(path: Path, label: str) -> tuple[dict | None, list[str]]:
    if not path.is_file():
        return None, []
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        return None, [f"{path}: {label} unparseable YAML: {e}"]
    if not isinstance(doc, dict):
        return None, [f"{path}: {label} is not a mapping"]
    return doc, []


def _is_nonempty_str(v: object) -> bool:
    return isinstance(v, str) and bool(v.strip())


def validate_dataset_spec(spider_dir: Path, manifest: dict | None = None) -> list[str]:
    """Validate spiders/<src>/dataset.yaml (L2 DatasetSpec declarations)."""
    path = ml.dataset_path(spider_dir)
    doc, errs = _load_l2(path, ml.DATASET_FILE)
    if doc is None:
        return errs
    src = spider_dir.name
    if (sid := doc.get("source_id")) is not None and sid != src:
        errs.append(f"{path}: source_id {sid!r} != directory name {src!r}")
    if (ver := doc.get("version")) is not None and not _is_nonempty_str(ver):
        errs.append(f"{path}: version must be a non-empty string")
    datasets = doc.get("datasets")
    if not isinstance(datasets, list) or not datasets:
        errs.append(f"{path}: datasets must be a non-empty list")
        return errs

    if manifest is None:
        manifest = ml.load_manifest(spider_dir)
    declared_commands: set[str] = set()
    if isinstance(manifest, dict) and isinstance(manifest.get("functions"), list):
        declared_commands = {str(f.get("command")) for f in manifest["functions"]
                             if isinstance(f, dict) and f.get("command")}

    seen_ids: set[str] = set()
    seen_commands: set[str] = set()
    for i, ds in enumerate(datasets):
        where = f"{path}: datasets[{i}]"
        if not isinstance(ds, dict):
            errs.append(f"{where} is not a mapping")
            continue
        command = ds.get("command")
        if not _is_nonempty_str(command):
            errs.append(f"{where}.command must be a non-empty string")
        else:
            if command in seen_commands:
                errs.append(f"{where}.command {command!r} is declared twice")
            seen_commands.add(command)
            if declared_commands and command not in declared_commands:
                errs.append(f"{where}.command {command!r} is not declared in manifest functions[]")
        ds_id = ds.get("dataset_id")
        if not _is_nonempty_str(ds_id) or any(ch.isspace() for ch in str(ds_id)):
            errs.append(f"{where}.dataset_id must be a non-empty id without whitespace")
        elif ds_id in seen_ids:
            errs.append(f"{where}.dataset_id {ds_id!r} is declared twice")
        else:
            seen_ids.add(ds_id)
        if (field := ds.get("period_field")) is not None:
            if not _is_nonempty_str(field):
                errs.append(f"{where}.period_field must be a non-empty key name")
            elif "." in field:
                errs.append(f"{where}.period_field {field!r} must be a top-level key "
                            "(nested paths are not supported)")
        cols = ds.get("columns")
        if not isinstance(cols, list) or not cols:
            errs.append(f"{where}.columns must be a non-empty list")
            cols = []
        names: set[str] = set()
        for j, col in enumerate(cols):
            cwhere = f"{where}.columns[{j}]"
            if not isinstance(col, dict):
                errs.append(f"{cwhere} must be a mapping")
                continue
            if not _is_nonempty_str(col.get("name")):
                errs.append(f"{cwhere}.name must be a non-empty string")
            elif col["name"] in names:
                errs.append(f"{cwhere}.name {col['name']!r} is declared twice")
            else:
                names.add(col["name"])
            if not _is_nonempty_str(col.get("type")):
                errs.append(f"{cwhere}.type must be a non-empty string")
        if (grain := ds.get("grain")) is not None:
            if not isinstance(grain, list) or not grain:
                errs.append(f"{where}.grain must be a non-empty list of column names")
            else:
                for g in grain:
                    if not isinstance(g, str) or g not in names:
                        errs.append(f"{where}.grain names {g!r} which is not a declared column")
        if (quality := ds.get("quality")) is not None:
            if not isinstance(quality, list):
                errs.append(f"{where}.quality must be a list")
            else:
                for j, q in enumerate(quality):
                    if not isinstance(q, dict) or not _is_nonempty_str(q.get("kind")):
                        errs.append(f"{where}.quality[{j}] must be a mapping with a 'kind'")
    return errs


def validate_bindings(spider_dir: Path) -> list[str]:
    """Validate spiders/<src>/bindings.yaml (L2 ConceptBinding + entities)."""
    path = ml.bindings_path(spider_dir)
    doc, errs = _load_l2(path, ml.BINDINGS_FILE)
    if doc is None:
        return errs
    src = spider_dir.name
    if (sid := doc.get("source_id")) is not None and sid != src:
        errs.append(f"{path}: source_id {sid!r} != directory name {src!r}")
    if (ver := doc.get("version")) is not None and not _is_nonempty_str(ver):
        errs.append(f"{path}: version must be a non-empty string")

    known_cols: set[str] = set()
    for d in ml.datasets_for(spider_dir):
        for c in d.get("columns") or []:
            if isinstance(c, dict) and c.get("name"):
                known_cols.add(str(c["name"]))
    if not known_cols:  # 过渡期：dataset.yaml 还没拆出来时按旧 manifest 的列校验
        man = ml.load_manifest(spider_dir)
        for fn in (man or {}).get("functions") or []:
            if isinstance(fn, dict):
                for c in fn.get("columns") or []:
                    if isinstance(c, dict) and c.get("name"):
                        known_cols.add(str(c["name"]))

    bindings = doc.get("bindings")
    if bindings is not None:
        if not isinstance(bindings, list):
            errs.append(f"{path}: bindings must be a list")
        else:
            seen: set[tuple[str, str]] = set()
            for i, b in enumerate(bindings):
                where = f"{path}: bindings[{i}]"
                if not isinstance(b, dict):
                    errs.append(f"{where} is not a mapping")
                    continue
                if not _is_nonempty_str(b.get("concept")):
                    errs.append(f"{where}.concept must be a non-empty string")
                col = b.get("column")
                if not _is_nonempty_str(col):
                    errs.append(f"{where}.column must be a non-empty string")
                elif known_cols and col not in known_cols:
                    errs.append(f"{where}.column {col!r} is not declared in any dataset")
                if _is_nonempty_str(b.get("concept")) and _is_nonempty_str(col):
                    key = (b["concept"], col)
                    if key in seen:
                        errs.append(f"{where}: duplicate binding {b['concept']!r} -> {col!r}")
                    seen.add(key)
    entities = doc.get("entities")
    if entities is not None:
        if not isinstance(entities, list):
            errs.append(f"{path}: entities must be a list")
        else:
            for i, e in enumerate(entities):
                if not isinstance(e, dict) or not _is_nonempty_str(e.get("entity_type")):
                    errs.append(f"{path}: entities[{i}] must be a mapping with 'entity_type'")
    return errs


def validate_l2(spider_dir: Path, manifest: dict | None = None) -> list[str]:
    """Validate the unit's L2 files (dataset.yaml / bindings.yaml) if present."""
    return validate_dataset_spec(spider_dir, manifest=manifest) + validate_bindings(spider_dir)


def main(argv: list[str]) -> int:
    root = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parents[1] / "spiders"
    manifests = sorted(root.glob("*/manifest.yaml"))
    if not manifests:
        print(f"validate_manifests: no manifests under {root}", file=sys.stderr)
        return 1
    errs: list[str] = []
    for m in manifests:
        errs.extend(validate(m))
    for e in errs:
        print(e, file=sys.stderr)
    print(f"validate_manifests: {len(manifests)} manifests, {len(errs)} violations")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
