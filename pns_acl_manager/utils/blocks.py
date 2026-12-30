# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""What a dialog says when it ends: titles, each with its lines."""

from odoo.tools import html_escape as escape


def text(blocks):
    """``[(title, [line])]`` as text: a line starts with ``- ``."""
    lines = []
    for title, names in blocks:
        lines.append(title)
        lines += ['- %s' % ' '.join(str(name).split()) for name in names]
    return '\n'.join(lines)


def html(content):
    """That text to paint, escaped."""
    out = ''
    for line in (content or '').splitlines():
        if line.startswith('- '):
            out += '<div class="ml-3 ms-3">%s</div>' % escape(line[2:])
        else:
            out += '<div class="mt-2"><strong>%s</strong></div>' % escape(line)
    return out
