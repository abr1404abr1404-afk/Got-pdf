from __future__ import annotations

import sys
import types

import main


def test_paddleocr_v3_constructor_does_not_pass_removed_show_log(monkeypatch):
    calls = []

    class PaddleOCRV3:
        def __init__(self, **kwargs):
            calls.append(kwargs)
            if "show_log" in kwargs:
                raise ValueError("Unknown argument: show_log")

    fake_module = types.ModuleType("paddleocr")
    fake_module.PaddleOCR = PaddleOCRV3
    monkeypatch.setitem(sys.modules, "paddleocr", fake_module)
    monkeypatch.setattr(main, "_paddle_instances", {})

    engine = main._get_paddle("ara")

    assert isinstance(engine, PaddleOCRV3)
    assert calls == [{
        "lang": "ar",
        "device": "cpu",
        "use_doc_orientation_classify": False,
        "use_doc_unwarping": False,
        "use_textline_orientation": True,
    }]
