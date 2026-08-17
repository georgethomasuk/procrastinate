from __future__ import annotations

import pytest
from django.core import exceptions as django_exceptions

import procrastinate.contrib.django
from procrastinate import exceptions, psycopg_connector
from procrastinate.contrib.aiopg import aiopg_connector
from procrastinate.contrib.django import django_connector as django_connector_module
from procrastinate.contrib.django import utils


@pytest.fixture
def django_connector(db):
    return django_connector_module.DjangoConnector(alias="default")


def test_wrap_exceptions__integrity_error(db):
    @procrastinate.contrib.django.app.task(queueing_lock="foo")
    def foo():
        pass

    with pytest.raises(exceptions.AlreadyEnqueued):
        foo.defer()
        foo.defer()


def test_wrap_exceptions_batch__integrity_error(db):
    @procrastinate.contrib.django.app.task(queueing_lock="bar")
    def bar():
        pass

    with pytest.raises(exceptions.AlreadyEnqueued):
        bar.batch_defer({}, {})


def test_get_sync_connector(django_connector):
    assert django_connector.get_sync_connector() is django_connector


def test_open(django_connector):
    assert django_connector.open() is None


def test_open_pool(django_connector):
    with pytest.raises(django_exceptions.ImproperlyConfigured):
        django_connector.open(pool=object())


def test_close(django_connector):
    assert django_connector.close() is None


async def test_open_async(django_connector):
    assert await django_connector.open_async() is None


async def test_open_pool_async(django_connector):
    with pytest.raises(django_exceptions.ImproperlyConfigured):
        await django_connector.open_async(pool=object())


async def test_close_async(django_connector):
    assert await django_connector.close_async() is None


async def test_execute_query_async(django_connector):
    assert (
        await django_connector.execute_query_async(
            "COMMENT ON TABLE \"procrastinate_jobs\" IS 'foo' "
        )
        is None
    )
    result = await django_connector.execute_query_one_async(
        "SELECT obj_description('public.procrastinate_jobs'::regclass)"
    )
    assert result == {"obj_description": "foo"}

    result = await django_connector.execute_query_all_async(
        "SELECT obj_description('public.procrastinate_jobs'::regclass)"
    )
    assert result == [{"obj_description": "foo"}]


def test_execute_query_sync(django_connector):
    assert (
        django_connector.execute_query(
            "COMMENT ON TABLE \"procrastinate_jobs\" IS 'foo' "
        )
        is None
    )
    result = django_connector.execute_query_one(
        "SELECT obj_description('public.procrastinate_jobs'::regclass)"
    )
    assert result == {"obj_description": "foo"}

    result = django_connector.execute_query_all(
        "SELECT obj_description('public.procrastinate_jobs'::regclass)"
    )
    assert result == [{"obj_description": "foo"}]


@pytest.mark.parametrize(
    "installed, type",
    [
        ({"psycopg"}, psycopg_connector.PsycopgConnector),
        ({"aiopg"}, aiopg_connector.AiopgConnector),
    ],
)
async def test_get_worker_connector(installed, type, django_connector, mocker):
    def package_is_installed(name):
        return name in installed

    mocker.patch(
        "procrastinate.contrib.django.utils.package_is_installed",
        side_effect=package_is_installed,
    )

    connector = django_connector.get_worker_connector()

    assert isinstance(connector, type)

    await connector.open_async()
    try:
        assert await connector.execute_query_one_async("SELECT 1 as x") == {"x": 1}
    finally:
        await connector.close_async()


async def test_get_worker_connector__params_resolved_per_connection(
    django_connector, mocker
):
    """
    Connection parameters are re-read on every connection attempt, so that a
    credential with a limited lifetime is not frozen at worker startup.
    """
    params = iter([{"password": "first"}, {"password": "second"}])
    mocker.patch(
        "procrastinate.contrib.django.utils.connector_params",
        side_effect=lambda alias: next(params),
    )

    connector = django_connector.get_worker_connector()
    kwargs = connector._pool_args["kwargs"]

    assert callable(kwargs)
    assert kwargs() == {"password": "first"}
    assert kwargs() == {"password": "second"}


async def test_get_worker_connector__params_frozen_on_old_psycopg_pool(
    django_connector, mocker
):
    """psycopg_pool < 3.3.0 doesn't accept callables, so pass a plain dict."""
    mocker.patch.object(psycopg_connector, "SUPPORTS_CALLABLE_POOL_PARAMS", False)

    connector = django_connector.get_worker_connector()
    kwargs = connector._pool_args["kwargs"]

    assert not callable(kwargs)
    assert kwargs == utils.connector_params("default")


async def test_get_worker_connector__error(django_connector, mocker):
    mocker.patch(
        "procrastinate.contrib.django.utils.package_is_installed",
        return_value=False,
    )

    with pytest.raises(django_exceptions.ImproperlyConfigured):
        django_connector.get_worker_connector()
