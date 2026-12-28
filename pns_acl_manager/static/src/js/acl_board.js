/** @odoo-module **/
/**
 * Users and Groups boards. A first column says which map the board shows and
 * whether it is in force. The Users board also has a last column with the
 * exempt users; it only reads: Odoo decides who is exempt, and it is changed
 * in Settings, not here.
 * Odoo 14: acl_board_v14.js. Owl 3 (Odoo 20+): no onWillUpdateProps; an
 * effect reloads when the board shows another map.
 *
 * SPDX-License-Identifier: Apache-2.0
 * Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
 */
import { onWillStart, proxy, useEffect } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { KanbanRenderer } from "@web/views/kanban/kanban_renderer";
import { kanbanView } from "@web/views/kanban/kanban_view";

export class AclBoardRenderer extends KanbanRenderer {
    static template = "pns_acl_manager.AclBoardRenderer";

    setup() {
        super.setup();
        this.orm = useService("orm");
        this.action = useService("action");
        this.exempt = proxy({ users: [] });
        this.board = proxy({ map: false });
        this.loadedFor = undefined;
        onWillStart(() => this.load());
        useEffect(() => {
            const mapId = this.boardMapId;
            if (this.loadedFor !== undefined && this.loadedFor !== mapId) {
                this.load();
            }
        });
    }

    get boardMapId() {
        const context = this.props.list.context || this.env.searchModel?.context || {};
        return context.acl_board_map_id || false;
    }

    async load() {
        this.loadedFor = this.boardMapId;
        const isUsers = this.props.list.resModel === "acl.profile.member";
        const [map, users] = await Promise.all([
            this.orm.call("acl.map", "board_header", [this.boardMapId]),
            isUsers ? this.orm.call("acl.profile.member", "board_exempt_users", []) : [],
        ]);
        this.board.map = map;
        this.exempt.users = users;
    }

    get mapKind() {
        return _t("Permission map");
    }

    openMap() {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "acl.map",
            res_id: this.board.map.id,
            views: [[false, "form"]],
        });
    }

    get exemptTitle() {
        return _t("Exempt users") + " (" + this.exempt.users.length + ")";
    }

    get exemptHint() {
        return _t("Odoo decides who is exempt. It is changed in Settings → Users → Access rights, not here.");
    }

    openExempt(userId) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "res.users",
            res_id: userId,
            views: [[false, "form"]],
        });
    }
}

registry.category("views").add("acl_board", {
    ...kanbanView,
    Renderer: AclBoardRenderer,
});
