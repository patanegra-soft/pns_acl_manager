/**
 * Tools of the ACL Manager lists and forms (Odoo 14-15), drawn by pns_base.
 * It only opens a wizard, with no selector inside: from the list, what is
 * general; from a form, what acts on that record (its id goes as active_id).
 * Odoo 16 and later: acl_tools.js (gear menu).
 *
 * SPDX-License-Identifier: Apache-2.0
 * Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
 */
odoo.define('pns_acl_manager.acl_tools', function (require) {
    "use strict";

    var tools = require('pns_base.tools');

    tools.add('pns_acl_manager.map', {
        model: 'acl.map',
        views: ['list', 'form'],
        action: 'pns_acl_manager.action_acl_tools_wizard',
    });
    tools.add('pns_acl_manager.history', {
        model: 'acl.history',
        views: ['form'],
        action: 'pns_acl_manager.action_acl_tools_wizard',
    });
});
