/** @odoo-module **/
/**
 * Tools in the gear menu of the ACL Manager lists and forms. It only opens a
 * wizard, with no selector inside: from the list, what is general; from a
 * form, what acts on that record (pns_base passes its id as active_id).
 * Odoo 14: acl_tools_v14.js.
 *
 * SPDX-License-Identifier: Apache-2.0
 * Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
 */
import { addTools } from "@pns_base/js/pns_tools";

const ACTION = "pns_acl_manager.action_acl_tools_wizard";

addTools("pns_acl_manager.map", { model: "acl.map", views: ["list", "form"], action: ACTION });
addTools("pns_acl_manager.history", { model: "acl.history", views: ["form"], action: ACTION });
