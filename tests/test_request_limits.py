import unittest

from request_limits import RequestBodyLimitMiddleware, SlidingWindowRateLimiter, validate_pixel_dimensions


class SlidingWindowRateLimiterTests(unittest.TestCase):
    def test_allows_up_to_limit_and_blocks_next_request(self):
        limiter = SlidingWindowRateLimiter()
        self.assertTrue(limiter.allow("client", 2, 60, now=10))
        self.assertTrue(limiter.allow("client", 2, 60, now=11))
        self.assertFalse(limiter.allow("client", 2, 60, now=12))

    def test_expired_events_are_removed(self):
        limiter = SlidingWindowRateLimiter()
        self.assertTrue(limiter.allow("client", 1, 10, now=1))
        self.assertFalse(limiter.allow("client", 1, 10, now=5))
        self.assertTrue(limiter.allow("client", 1, 10, now=11))

    def test_keys_are_isolated(self):
        limiter = SlidingWindowRateLimiter()
        self.assertTrue(limiter.allow("a", 1, 60, now=1))
        self.assertTrue(limiter.allow("b", 1, 60, now=1))

    def test_key_storage_is_bounded(self):
        limiter = SlidingWindowRateLimiter(max_keys=2)
        for index in range(10):
            self.assertTrue(limiter.allow(f"client-{index}", 1, 60, now=1))
        self.assertLessEqual(len(limiter._events), 2)

    def test_invalid_limits_are_rejected(self):
        limiter = SlidingWindowRateLimiter()
        with self.assertRaises(ValueError):
            limiter.allow("client", 0, 60, now=1)

    def test_pixel_dimensions_are_checked_before_decoding(self):
        self.assertEqual(validate_pixel_dimensions(100, 100, 10000), 10000)
        with self.assertRaises(ValueError):
            validate_pixel_dimensions(101, 100, 10000)
        with self.assertRaises(ValueError):
            validate_pixel_dimensions(0, 100, 10000)


if __name__ == "__main__":
    unittest.main()

class RequestBodyLimitMiddlewareTests(unittest.IsolatedAsyncioTestCase):
    async def test_content_length_rejected_early(self):
        called=False; messages=[]
        async def app(scope,receive,send):
            nonlocal called; called=True
        async def receive(): return {"type":"http.request","body":b"","more_body":False}
        async def send(message): messages.append(message)
        await RequestBodyLimitMiddleware(app,5)({"type":"http","headers":[(b"content-length",b"6")]},receive,send)
        self.assertFalse(called); self.assertEqual(messages[0]["status"],413)
    async def test_accepts_body_exactly_at_limit(self):
        messages=[]
        async def receive():
            return {"type":"http.request","body":b"12345","more_body":False}
        async def send(message):
            messages.append(message)
        async def app(scope,inner_receive,inner_send):
            await inner_receive()
            await inner_send({"type":"http.response.start","status":200,"headers":[]})
            await inner_send({"type":"http.response.body","body":b"ok"})
        await RequestBodyLimitMiddleware(app,5)(
            {"type":"http","headers":[]},receive,send
        )
        self.assertEqual(messages[0]["status"],200)

    async def test_non_http_scope_passes_through_unchanged(self):
        messages=[]
        async def receive():
            return {"type":"lifespan.startup"}
        async def send(message):
            messages.append(message)
        async def app(scope,inner_receive,inner_send):
            await inner_receive()
            await inner_send({"type":"lifespan.startup.complete"})
        await RequestBodyLimitMiddleware(app,5)(
            {"type":"lifespan","headers":[]},receive,send
        )
        self.assertEqual(messages,[{"type":"lifespan.startup.complete"}])

    async def test_chunked_body_rejected(self):
        chunks=iter([b"123",b"456"]); messages=[]
        async def receive(): return {"type":"http.request","body":next(chunks),"more_body":True}
        async def send(message): messages.append(message)
        async def app(scope,inner_receive,inner_send):
            while True:
                msg=await inner_receive()
                if not msg.get("more_body"): break
        await RequestBodyLimitMiddleware(app,5)({"type":"http","headers":[]},receive,send)
        self.assertEqual(messages[0]["status"],413)

