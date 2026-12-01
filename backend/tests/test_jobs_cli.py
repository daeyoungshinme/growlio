"""알림 잡 단독 실행 CLI(plans/163 C) — GitHub Actions 백업."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.jobs import cli


def test_unknown_job_returns_usage_error(capsys):
    assert cli.main(["dip-buy-day", "rebalancing-auto"]) == 2
    assert "rebalancing-auto" in capsys.readouterr().err


def test_job_table_has_no_order_jobs():
    """주문·브로커 조회 잡은 백업 실행 대상이 아니다 — 자격증명 키를 Actions에 두지 않는다."""
    assert set(cli._jobs()) == set(cli.JOB_NAMES)
    assert all("rebalancing" not in name for name in cli.JOB_NAMES)


@pytest.mark.asyncio
async def test_run_executes_jobs_in_order_and_closes_resources():
    order: list[str] = []
    jobs = {name: AsyncMock(side_effect=lambda n=name: order.append(n)) for name in cli.JOB_NAMES}
    engine = AsyncMock()
    with (
        patch.object(cli, "_jobs", return_value=jobs),
        patch("app.core.database.engine", engine),
        patch("app.providers.http_client.close_http_client", AsyncMock()) as close_http,
        patch("app.core.cache_store.close_cache_store", AsyncMock()) as close_cache,
    ):
        await cli.run(["dca-missed", "dip-buy-day"])
    assert order == ["dca-missed", "dip-buy-day"]
    engine.dispose.assert_awaited_once()
    close_http.assert_awaited_once()
    close_cache.assert_awaited_once()


def test_main_runs_all_jobs_by_default():
    with (
        patch.object(cli, "configure_logging"),
        patch.object(cli, "_init_sentry"),
        patch.object(cli, "run", AsyncMock()) as run,
    ):
        assert cli.main([]) == 0
    run.assert_awaited_once_with(list(cli.JOB_NAMES))


def test_cli_does_not_touch_scheduler_heartbeat():
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(cli))
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert "app.jobs.scheduler_heartbeat" not in imported
    assert "app.scheduler" not in imported
