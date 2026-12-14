"""/v1/runs/{run_id}/events reader lifecycle: reconnect and takeover (R028).

Before the fix, an SSE reader that disconnected mid-run removed the run's
event queue from the registry even though the run was still executing:
later events were dropped, a reconnect got 404, and two concurrent readers
split one run's events between them.

These exercise the queue/reader bookkeeping the handler uses directly, on a
plain asyncio loop (no HTTP server).
"""

import asyncio

from gateway.config import PlatformConfig
from gateway.platforms.api_server import (
    APIServerAdapter,
    _next_run_stream_event,
    _requeue_run_event_front,
    _RunEventQueue,
)

RUN = "run_test"


def _adapter_with_run():
    adapter = APIServerAdapter(PlatformConfig(enabled=True, extra={}))
    q = _RunEventQueue()
    adapter._run_streams[RUN] = q
    adapter._run_streams_created[RUN] = 0.0
    return adapter, q


def _ev(n):
    return {"event": "message.delta", "run_id": RUN, "delta": str(n)}


def test_disconnect_keeps_queue_and_reconnect_gets_rest_and_terminal():
    async def scenario():
        adapter, q = _adapter_with_run()
        q.put_nowait(_ev(1))

        token, sup = adapter._attach_run_stream_reader(RUN)
        assert await _next_run_stream_event(q, sup, 1.0) == ("event", _ev(1))
        # Client drops while the run is still going.
        adapter._detach_run_stream_reader(RUN, q, token, terminated=False)

        assert adapter._run_streams.get(RUN) is q
        assert RUN not in adapter._run_stream_subscribers
        # Retention window restarts from the disconnect.
        assert adapter._run_streams_created[RUN] > 0.0

        # The run keeps producing, then ends.
        q.put_nowait(_ev(2))
        q.put_nowait(_ev(3))
        q.put_nowait(None)

        token2, sup2 = adapter._attach_run_stream_reader(RUN)
        got = []
        while True:
            kind, item = await _next_run_stream_event(q, sup2, 1.0)
            assert kind == "event"
            if item is None:
                break
            got.append(item)
        assert got == [_ev(2), _ev(3)]
        adapter._detach_run_stream_reader(RUN, q, token2, terminated=True)
        assert RUN not in adapter._run_streams
        assert RUN not in adapter._run_streams_created

    asyncio.run(scenario())


def test_second_reader_takes_over_without_splitting_events():
    async def scenario():
        adapter, q = _adapter_with_run()
        token_a, sup_a = adapter._attach_run_stream_reader(RUN)
        waiting_a = asyncio.ensure_future(_next_run_stream_event(q, sup_a, 5.0))
        await asyncio.sleep(0)

        token_b, sup_b = adapter._attach_run_stream_reader(RUN)
        assert await asyncio.wait_for(waiting_a, 1.0) == ("superseded", None)
        # The displaced reader's cleanup must not unsubscribe the new one.
        adapter._detach_run_stream_reader(RUN, q, token_a, terminated=False)
        assert RUN in adapter._run_stream_subscribers
        assert adapter._run_streams.get(RUN) is q

        q.put_nowait(_ev(1))
        q.put_nowait(_ev(2))
        assert await _next_run_stream_event(q, sup_b, 1.0) == ("event", _ev(1))
        assert await _next_run_stream_event(q, sup_b, 1.0) == ("event", _ev(2))

    asyncio.run(scenario())


def test_takeover_racing_an_arriving_event_does_not_lose_it():
    async def scenario():
        adapter, q = _adapter_with_run()
        _token_a, sup_a = adapter._attach_run_stream_reader(RUN)
        waiting_a = asyncio.ensure_future(_next_run_stream_event(q, sup_a, 5.0))
        await asyncio.sleep(0)

        # Event arrives and a new reader attaches in the same loop turn.
        q.put_nowait(_ev(1))
        q.put_nowait(_ev(2))
        _token_b, sup_b = adapter._attach_run_stream_reader(RUN)

        assert await asyncio.wait_for(waiting_a, 1.0) == ("superseded", None)
        assert await _next_run_stream_event(q, sup_b, 1.0) == ("event", _ev(1))
        assert await _next_run_stream_event(q, sup_b, 1.0) == ("event", _ev(2))

    asyncio.run(scenario())


def test_undelivered_event_returns_to_head_of_queue():
    async def scenario():
        q = _RunEventQueue()
        q.put_nowait(_ev(2))
        _requeue_run_event_front(q, _ev(1))
        assert q.get_nowait() == _ev(1)
        assert q.get_nowait() == _ev(2)

    asyncio.run(scenario())


def test_keepalive_timeout_leaves_queue_untouched():
    async def scenario():
        q = _RunEventQueue()
        sup = asyncio.Event()
        assert await _next_run_stream_event(q, sup, 0.01) == ("timeout", None)
        q.put_nowait(_ev(1))
        assert await _next_run_stream_event(q, sup, 1.0) == ("event", _ev(1))

    asyncio.run(scenario())
