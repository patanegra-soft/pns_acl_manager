# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""pns_acl_manager — PATANEGRA Soft (https://patanegra.com).

Part of Patanegra Soft Suite. Permission maps: who holds which Odoo groups,
as a few profiles, put in force with a preview and a history nobody
changes. Apache-2.0.
"""

from . import models
from . import wizard
from .hooks import post_init_hook, uninstall_hook  # noqa: F401
