# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Odoo 14-15 screens: ``$('<div>', {name: value})`` calls the jQuery method
called ``name`` when there is one. jQuery UI brings ``draggable()``, so the
HTML attribute written there throws and the board stays blank."""

import re
from pathlib import Path

JS = Path(__file__).resolve().parents[1] / 'stacks/owl1/pns_acl_manager/static/src/js'
UI_METHOD = re.compile(
    r"\$\(\s*['\"]<[^)]*?\{[^}]*?\b(?:draggable|droppable|resizable|sortable|selectable|tooltip)['\"]?\s*:",
    re.S,
)


def test_no_jquery_ui_method_as_a_property():
    files = sorted(JS.rglob('*.js'))
    assert files
    assert UI_METHOD.search("$('<div>', {class: 'c', draggable: 'true'})")
    for path in files:
        assert not UI_METHOD.search(path.read_text(encoding='utf-8')), path.name
