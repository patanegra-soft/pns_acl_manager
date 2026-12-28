# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Read the JSON the ACL Manager agent answers with."""

import json
import logging
import re

_logger = logging.getLogger(__name__)


def read_text(response):
    """The text of a chat completion, or ''."""
    if not response:
        return ''
    try:
        content = response['choices'][0]['message']['content']
    except (KeyError, IndexError, TypeError):
        _logger.warning('ACL agent: unexpected response shape: %r', response)
        return ''
    if isinstance(content, list):
        content = ''.join(
            part.get('text', '')
            for part in content
            if isinstance(part, dict)
        )
    return (content or '').strip()


def parse_json(text):
    """The JSON object or list in ``text`` (fences and chatter around it are
    dropped), or None."""
    raw = (text or '').strip()
    if not raw:
        return None
    if raw.startswith('```'):
        raw = re.sub(r'^```(?:json)?\s*', '', raw)
        raw = re.sub(r'\s*```$', '', raw)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        match = re.search(r'[\[{][\s\S]*[\]}]', raw)
        if not match:
            return None
        try:
            return json.loads(match.group(0))
        except json.JSONDecodeError:
            return None


def items(data, key):
    """The list under ``key``, or the list itself."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get(key), list):
        return data[key]
    return []
