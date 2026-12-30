/** @odoo-module **/
/**
 * Users and Groups boards. A first column says which map the board shows and
 * whether it is in force. The Users board also has a last column with the
 * exempt users: Odoo decides who is exempt (Settings), and a card dragged onto
 * a profile puts that person in it. The profiles keep the order a person gives
 * them, dragging a column or a row of the left panel.
 * Odoo 14: acl_board_v14.js. Owl 3 (Odoo 20+): no onWillUpdateProps; an
 * effect reloads when the board shows another map.
 *
 * SPDX-License-Identifier: Apache-2.0
 * Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
 */
import { onMounted, onWillStart, onWillUnmount, proxy, useEffect } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { KanbanRenderer } from "@web/views/kanban/kanban_renderer";
import { kanbanView } from "@web/views/kanban/kanban_view";

const EXEMPT_TYPE = "application/x-acl-exempt-user";
const PROFILE_TYPE = "application/x-acl-profile";
const PANEL_ROW = ".o_search_panel_filter_value";

/** The profile a column stands for, or null. */
function profileOfGroup(group) {
    const value = group && (Array.isArray(group.value) ? group.value[0] : group.value);
    return Number.isInteger(value) ? value : null;
}

/** The profile of a row of the left panel: the id of its checkbox ends with it. */
function profileOfRow(row) {
    const input = row && row.querySelector("input[id]");
    const found = /_input_(\d+)$/.exec(input ? input.id : "");
    return found ? parseInt(found[1], 10) : null;
}

/** Whether the pointer is on the lower half of the row. */
function isLowerHalf(row, clientY) {
    const box = row.getBoundingClientRect();
    return clientY > box.top + box.height / 2;
}

function clearPanelMarks() {
    for (const row of document.querySelectorAll(".o_acl_drop_before, .o_acl_drop_after")) {
        row.classList.remove("o_acl_drop_before", "o_acl_drop_after");
    }
}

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
        const listeners = {
            mouseover: (ev) => this.onPanelOver(ev),
            dragstart: (ev) => this.onPanelDragStart(ev),
            dragover: (ev) => {
                this.onExemptDragOver(ev);
                this.onPanelDragOver(ev);
            },
            dragend: clearPanelMarks,
            drop: (ev) => {
                this.onExemptDrop(ev);
                this.onPanelDrop(ev);
            },
        };
        onMounted(() => {
            for (const [name, listener] of Object.entries(listeners)) {
                document.addEventListener(name, listener);
            }
        });
        onWillUnmount(() => {
            for (const [name, listener] of Object.entries(listeners)) {
                document.removeEventListener(name, listener);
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
        return _t("Odoo decides who is exempt, in Settings → Users → Access rights. Drag a card onto a profile to put the person in it: only See confidential information follows the profile.");
    }

    openExempt(userId) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "res.users",
            res_id: userId,
            views: [[false, "form"]],
        });
    }

    /** An exempt card is dragged onto a profile column: it puts that person
     *  in the profile (a person already in the map moves). Only the key of
     *  the confidential information follows the profile for them. */
    dragExempt(ev, userId) {
        ev.dataTransfer.setData(EXEMPT_TYPE, String(userId));
        ev.dataTransfer.effectAllowed = "move";
    }

    exemptColumn(ev) {
        const board = ev.target.closest && ev.target.closest(".o_acl_board");
        const column = ev.target.closest && ev.target.closest(".o_kanban_group");
        if (!board || !column || !board.contains(column)) {
            return null;
        }
        const groups = this.props.list.groups || [];
        let group = groups.find((g) => String(g.id) === column.dataset.id);
        if (!group) {
            const columns = [...board.querySelectorAll(".o_kanban_group")];
            group = groups[columns.indexOf(column)];
        }
        return profileOfGroup(group);
    }

    onExemptDragOver(ev) {
        if ([...(ev.dataTransfer?.types || [])].includes(EXEMPT_TYPE) && this.exemptColumn(ev)) {
            ev.preventDefault();
            ev.dataTransfer.dropEffect = "move";
        }
    }

    async onExemptDrop(ev) {
        const userId = parseInt(ev.dataTransfer?.getData(EXEMPT_TYPE), 10);
        const profileId = this.exemptColumn(ev);
        if (!userId || !profileId) {
            return;
        }
        ev.preventDefault();
        await this.orm.create("acl.profile.member", [{ profile_id: profileId, user_id: userId }]);
        await this.action.doAction("soft_reload");
    }

    /** A dragged column: the server keeps the order of the whole map, also of
     *  the profiles this board does not show. */
    async sortGroupDrop(dataGroupId, { previous }) {
        const { groupByField, groups } = this.props.list;
        if (groupByField.name !== "profile_id") {
            return super.sortGroupDrop(...arguments);
        }
        const moved = groups.find((g) => String(g.id) === String(dataGroupId));
        const rest = groups.filter((g) => g !== moved);
        // The first column has no other before it: only the one of the map.
        const before = rest.findIndex((g) => previous && String(g.id) === previous.dataset.id);
        rest.splice(before + 1, 0, moved);
        await this.saveProfileOrder(rest.map(profileOfGroup).filter(Boolean));
    }

    async saveProfileOrder(ids) {
        await this.orm.call("acl.profile", "board_resequence", [ids]);
        await this.readAgain();
    }

    /** Reads the left panel and the board again. */
    async readAgain() {
        await this.env.searchModel._notify();
    }

    /** A card dropped on another profile: once saved, the whole board is read
     *  again. The profile may have had that group already, and the figures of
     *  the left panel change. */
    async sortRecordDrop() {
        await super.sortRecordDrop(...arguments);
        await this.readAgain();
    }

    /** The rows of the left panel are dragged up and down. */
    panelRow(ev) {
        const row = ev.target.closest && ev.target.closest(PANEL_ROW);
        return profileOfRow(row) ? row : null;
    }

    onPanelOver(ev) {
        const row = this.panelRow(ev);
        if (row) {
            row.setAttribute("draggable", "true");
            row.setAttribute("title", _t("Drag to change the order of the profiles"));
        }
    }

    onPanelDragStart(ev) {
        const row = this.panelRow(ev);
        if (row) {
            ev.dataTransfer.setData(PROFILE_TYPE, String(profileOfRow(row)));
            ev.dataTransfer.effectAllowed = "move";
        }
    }

    onPanelDragOver(ev) {
        const row = this.panelRow(ev);
        if (!row || ![...(ev.dataTransfer?.types || [])].includes(PROFILE_TYPE)) {
            return;
        }
        ev.preventDefault();
        ev.dataTransfer.dropEffect = "move";
        clearPanelMarks();
        row.classList.add(isLowerHalf(row, ev.clientY) ? "o_acl_drop_after" : "o_acl_drop_before");
    }

    async onPanelDrop(ev) {
        const moved = parseInt(ev.dataTransfer?.getData(PROFILE_TYPE), 10);
        const row = this.panelRow(ev);
        clearPanelMarks();
        if (!moved || !row) {
            return;
        }
        ev.preventDefault();
        const target = profileOfRow(row);
        if (moved === target) {
            return;
        }
        const ids = [...document.querySelectorAll(PANEL_ROW)]
            .map(profileOfRow)
            .filter((id) => id && id !== moved);
        ids.splice(ids.indexOf(target) + (isLowerHalf(row, ev.clientY) ? 1 : 0), 0, moved);
        await this.saveProfileOrder(ids);
    }
}

registry.category("views").add("acl_board", {
    ...kanbanView,
    Renderer: AclBoardRenderer,
});
