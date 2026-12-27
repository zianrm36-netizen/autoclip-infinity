"""Full test suite T1-T12 plus Supervisor runtime integration."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from router import (
    AIClipRouter,
    AllProvidersExhausted,
    ProviderStatus,
    RouterConfig,
    RouterFatal,
)
from router.adapters import MockAdapter, error_response, ok_response


def mk_router(order, adapters, max_retries=1):
    cfg = RouterConfig(order=order, max_retries=max_retries, timeout_s=5.0)
    return AIClipRouter(adapters, cfg)


class TestRouterT1toT6(unittest.TestCase):
    def test_T1_happy_path(self):
        m1 = MockAdapter("groq", [ok_response("hello", 10)])
        r = mk_router(["groq"], {"groq": m1})
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(resp.content, "hello")

    @patch("router.core.time.sleep", return_value=None)
    def test_T2_429_short_retry(self, _sleep):
        m1 = MockAdapter("groq", [
            error_response(429, "rate_limit", retry_after_s=2.0),
            ok_response("retried", 20),
        ])
        r = mk_router(["groq"], {"groq": m1})
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(resp.content, "retried")
        _sleep.assert_called_once()

    def test_T3_429_long_switch(self):
        m1 = MockAdapter("groq", [error_response(429, "quota", retry_after_s=60.0)])
        m2 = MockAdapter("gemini", [ok_response("from_gemini", 15)])
        r = mk_router(["groq", "gemini"], {"groq": m1, "gemini": m2})
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(resp.content, "from_gemini")
        self.assertEqual(r.states["groq"].status, ProviderStatus.OPEN)

    def test_T4_429_no_header(self):
        m1 = MockAdapter("groq", [error_response(429, "rate_limit")])
        m2 = MockAdapter("gemini", [ok_response("ok", 10)])
        r = mk_router(["groq", "gemini"], {"groq": m1, "gemini": m2})
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        st = r.states["groq"]
        self.assertEqual(st.status, ProviderStatus.OPEN)
        self.assertGreater(st.cooldown_until, 0)

    @patch("router.core.time.sleep", return_value=None)
    def test_503_transient_retry_then_success(self, _sleep):
        m1 = MockAdapter("gemini", [
            error_response(503, "service_unavailable"),
            ok_response("recovered", 10),
        ])
        r = mk_router(["gemini"], {"gemini": m1}, max_retries=1)
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(resp.content, "recovered")
        self.assertEqual(len(m1.calls), 2)
        _sleep.assert_called_once()

    @patch("router.core.time.sleep", return_value=None)
    def test_empty_response_retry_then_success(self, _sleep):
        m1 = MockAdapter("groq", [
            error_response(200, "empty_response"),
            ok_response("non_empty", 10),
        ])
        r = mk_router(["groq"], {"groq": m1}, max_retries=1)
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(resp.content, "non_empty")
        self.assertEqual(len(m1.calls), 2)
        _sleep.assert_called_once()

    def test_T5_500_switch(self):
        m1 = MockAdapter("groq", [error_response(500, "server_error")])
        m2 = MockAdapter("gemini", [ok_response("ok", 10)])
        r = mk_router(["groq", "gemini"], {"groq": m1, "gemini": m2})
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(r.states["groq"].status, ProviderStatus.DEGRADED)

    @patch("router.core.time.sleep", return_value=None)
    def test_T6_timeout_retry_switch(self, _sleep):
        m1 = MockAdapter("groq", [
            error_response(None, "timeout"),
            error_response(None, "timeout"),
        ])
        m2 = MockAdapter("gemini", [ok_response("ok", 10)])
        r = mk_router(["groq", "gemini"], {"groq": m1, "gemini": m2})
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(len(m1.calls), 2)
        self.assertEqual(r.states["groq"].status, ProviderStatus.DEGRADED)


class TestRouterT7toT12(unittest.TestCase):
    def test_T7_401_auth_fail(self):
        m1 = MockAdapter("groq", [error_response(401, "auth_error")])
        m2 = MockAdapter("gemini", [ok_response("ok", 10)])
        r = mk_router(["groq", "gemini"], {"groq": m1, "gemini": m2})
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(r.states["groq"].status, ProviderStatus.DISABLED)

    def test_T8_400_bad_request_fatal(self):
        m1 = MockAdapter("groq", [error_response(400, "bad_request")])
        m2 = MockAdapter("gemini", [ok_response("never", 10)])
        r = mk_router(["groq", "gemini"], {"groq": m1, "gemini": m2})
        with self.assertRaises(RouterFatal):
            r.route_call([{"role": "user", "content": "hi"}])
        self.assertEqual(len(m2.calls), 0)

    def test_T9_all_exhausted(self):
        order = ["groq", "gemini", "openrouter"]
        adapters = {
            name: MockAdapter(name, [error_response(429, "quota", retry_after_s=60.0)])
            for name in order
        }
        r = mk_router(order, adapters)
        with self.assertRaises(AllProvidersExhausted) as ctx:
            r.route_call([{"role": "user", "content": "hi"}])
        self.assertEqual(len(ctx.exception.reasons), 3)

    def test_T10_cooldown_expiry(self):
        import time
        m1 = MockAdapter("groq", [ok_response("back_online", 10)])
        r = mk_router(["groq"], {"groq": m1})
        st = r.states["groq"]
        st.status = ProviderStatus.OPEN
        st.cooldown_until = time.time() - 1.0
        resp = r.route_call([{"role": "user", "content": "hi"}])
        self.assertTrue(resp.ok)
        self.assertEqual(resp.content, "back_online")
        self.assertEqual(len(m1.calls), 1)

    def test_T11_circuit_breaker(self):
        m1 = MockAdapter("groq", [
            error_response(500, "e1"),
            error_response(500, "e2"),
            error_response(500, "e3"),
        ])
        r = mk_router(["groq"], {"groq": m1})
        for _ in range(3):
            with self.assertRaises(AllProvidersExhausted):
                r.route_call([{"role": "user", "content": "hi"}])
        self.assertEqual(r.states["groq"].status, ProviderStatus.OPEN)
        with self.assertRaises(AllProvidersExhausted):
            r.route_call([{"role": "user", "content": "hi"}])
        self.assertEqual(len(m1.calls), 3)

    def test_T12_daily_reset(self):
        m1 = MockAdapter("groq", [ok_response("ok", 10)])
        r = mk_router(["groq"], {"groq": m1})
        st = r.states["groq"]
        st.status = ProviderStatus.OPEN
        st.last_error = "quota exhausted"
        st.quota_hits_today = 5
        st.reset_daily_quota()
        self.assertEqual(st.quota_hits_today, 0)
        self.assertEqual(st.status, ProviderStatus.HEALTHY)


class TestSupervisorRuntimeProviderBudget(unittest.TestCase):
    def test_runtime_failover_uses_planned_provider_order(self):
        groq = MockAdapter("groq", [error_response(500, "server_error")])
        gemini = MockAdapter("gemini", [error_response(500, "server_error")])
        openrouter = MockAdapter("openrouter", [ok_response("fallback worked", 5)])
        router = mk_router(
            ["groq", "gemini", "openrouter"],
            {"groq": groq, "gemini": gemini, "openrouter": openrouter},
            max_retries=9,
        )
        result = router.route_call([{"role": "user", "content": "test"}])
        self.assertTrue(result.ok)
        self.assertEqual(result.content, "fallback worked")
        self.assertEqual([len(x.calls) for x in (groq, gemini, openrouter)], [1, 1, 1])

    @patch("router.core.time.sleep", return_value=None)
    def test_global_attempt_budget_caps_retries_at_four(self, _sleep):
        groq = MockAdapter("groq", [error_response(None, "timeout") for _ in range(4)])
        gemini = MockAdapter("gemini", [ok_response("must not be called", 1)])
        openrouter = MockAdapter("openrouter", [ok_response("must not be called", 1)])
        router = mk_router(
            ["groq", "gemini", "openrouter"],
            {"groq": groq, "gemini": gemini, "openrouter": openrouter},
            max_retries=9,
        )
        with self.assertRaises(AllProvidersExhausted):
            router.route_call([{"role": "user", "content": "test"}])
        self.assertEqual(len(groq.calls), 4)
        self.assertEqual(len(gemini.calls), 0)
        self.assertEqual(len(openrouter.calls), 0)

    def test_unconfigured_provider_is_not_called(self):
        groq = MockAdapter("groq", [error_response(401, "auth_error")])
        gemini = MockAdapter("gemini", [ok_response("gemini selected", 1)])
        router = mk_router(["groq", "gemini"], {"groq": groq, "gemini": gemini})
        result = router.route_call([{"role": "user", "content": "test"}])
        self.assertEqual(result.content, "gemini selected")
        self.assertEqual(len(groq.calls), 1)
        self.assertEqual(len(gemini.calls), 1)

    def test_fourth_provider_is_reachable_with_one_attempt_each(self):
        groq = MockAdapter("groq", [error_response(503, "unavailable")])
        gemini = MockAdapter("gemini", [error_response(503, "unavailable")])
        openrouter = MockAdapter("openrouter", [error_response(503, "unavailable")])
        zai = MockAdapter("zai", [ok_response("zai fallback", 5)])
        router = mk_router(
            ["groq", "gemini", "openrouter", "zai"],
            {"groq": groq, "gemini": gemini, "openrouter": openrouter, "zai": zai},
            max_retries=0,
        )
        result = router.route_call([{"role": "user", "content": "fourth provider"}])
        self.assertTrue(result.ok)
        self.assertEqual(result.content, "zai fallback")
        self.assertEqual([len(x.calls) for x in (groq, gemini, openrouter, zai)], [1, 1, 1, 1])


if __name__ == "__main__":
    unittest.main()


class TestProviderFailoverMatrix(unittest.TestCase):
    def test_server_error_then_auth_disable_then_final_provider_success(self):
        groq = MockAdapter("groq", [error_response(500, "unavailable")])
        gemini = MockAdapter("gemini", [error_response(401, "bad_credentials")])
        openrouter = MockAdapter("openrouter", [ok_response("third provider", 4)])
        router = mk_router(
            ["groq", "gemini", "openrouter"],
            {"groq": groq, "gemini": gemini, "openrouter": openrouter},
            max_retries=8,
        )
        result = router.route_call([{"role": "user", "content": "matrix"}])
        self.assertEqual(result.content, "third provider")
        self.assertEqual([len(x.calls) for x in (groq, gemini, openrouter)], [1, 1, 1])
        self.assertEqual(router.states["gemini"].status, ProviderStatus.DISABLED)

    def test_long_rate_limit_cools_provider_then_uses_next(self):
        groq = MockAdapter("groq", [error_response(429, "quota", retry_after_s=90)])
        gemini = MockAdapter("gemini", [ok_response("cooldown fallback", 4)])
        router = mk_router(["groq", "gemini"], {"groq": groq, "gemini": gemini})
        result = router.route_call([{"role": "user", "content": "quota"}])
        self.assertEqual(result.content, "cooldown fallback")
        self.assertEqual(router.states["groq"].status, ProviderStatus.OPEN)
        self.assertEqual(router.states["groq"].quota_hits_today, 1)
        self.assertEqual(len(groq.calls), 1)

    @patch("router.core.time.sleep", return_value=None)
    def test_short_rate_limit_retries_consume_global_budget(self, _sleep):
        groq = MockAdapter("groq", [
            error_response(429, "rate_limit", retry_after_s=1),
            error_response(429, "rate_limit", retry_after_s=1),
            error_response(429, "rate_limit", retry_after_s=1),
            error_response(429, "rate_limit", retry_after_s=1),
            ok_response("must not exceed budget", 1),
        ])
        gemini = MockAdapter("gemini", [ok_response("must not be called", 1)])
        openrouter = MockAdapter("openrouter", [ok_response("must not be called", 1)])
        router = mk_router(
            ["groq", "gemini", "openrouter"],
            {"groq": groq, "gemini": gemini, "openrouter": openrouter},
            max_retries=20,
        )
        with self.assertRaises(AllProvidersExhausted):
            router.route_call([{"role": "user", "content": "budget"}])
        self.assertEqual(len(groq.calls), 4)
        self.assertEqual(len(gemini.calls), 0)
        self.assertEqual(len(openrouter.calls), 0)
        self.assertLessEqual(sum(len(x.calls) for x in (groq, gemini, openrouter)), 4)

    def test_all_providers_fail_without_exceeding_global_budget(self):
        adapters = {
            name: MockAdapter(name, [error_response(500, "unavailable")])
            for name in ("groq", "gemini", "openrouter")
        }
        router = mk_router(
            ["groq", "gemini", "openrouter"], adapters, max_retries=10
        )
        with self.assertRaises(AllProvidersExhausted):
            router.route_call([{"role": "user", "content": "exhaust"}])
        self.assertEqual(
            sum(len(adapter.calls) for adapter in adapters.values()), 3
        )

    def test_adapter_timeout_exception_is_retried_only_within_global_cap(self):
        class RaisingAdapter:
            def __init__(self):
                self.calls = 0

            def call(self, messages, model=None, timeout_s=None):
                self.calls += 1
                raise TimeoutError("simulated network timeout")

        adapter = RaisingAdapter()
        router = mk_router(["groq"], {"groq": adapter}, max_retries=20)
        with patch("router.core.time.sleep", return_value=None):
            with self.assertRaises(AllProvidersExhausted):
                router.route_call([{"role": "user", "content": "exception"}])
        self.assertEqual(adapter.calls, 4)


class TestEmptyBodyCrossProviderFailover(unittest.TestCase):
    def test_http_200_empty_body_switches_to_next_configured_ai(self):
        empty_groq = MockAdapter("groq", [ok_response("   ", 8)])
        working_gemini = MockAdapter("gemini", [ok_response("valid editorial JSON", 12)])
        router = mk_router(
            ["groq", "gemini"],
            {"groq": empty_groq, "gemini": working_gemini},
            max_retries=0,
        )

        response = router.route_call([{"role": "user", "content": "return JSON"}])

        self.assertTrue(response.ok)
        self.assertEqual(response.content, "valid editorial JSON")
        self.assertEqual(len(empty_groq.calls), 1)
        self.assertEqual(len(working_gemini.calls), 1)
        self.assertEqual(router.states["groq"].status, ProviderStatus.DEGRADED)
        self.assertEqual(router.states["gemini"].status, ProviderStatus.HEALTHY)
