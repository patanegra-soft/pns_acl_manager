/**
 * Users and Groups boards (Odoo 14). A first column says which map the
 * board shows and whether it is in force. The Users board also has a last
 * column with the exempt users: Odoo decides who is exempt (Settings), and a
 * card dragged onto a profile puts that person in it. The profiles keep the
 * order a person gives them, dragging a column or a row of the left panel.
 *
 * SPDX-License-Identifier: Apache-2.0
 * Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
 */
odoo.define('pns_acl_manager.acl_board', function (require) {
    "use strict";

    const KanbanController = require('web.KanbanController');
    const KanbanRenderer = require('web.KanbanRenderer');
    const KanbanView = require('web.KanbanView');
    const viewRegistry = require('web.view_registry');
    const { _t } = require('web.core');
    const EXEMPT_TYPE = 'application/x-acl-exempt-user';
    const PROFILE_TYPE = 'application/x-acl-profile';
    const PANEL_ROW = '.o_search_panel_filter_value';

    /** The profile of a row of the left panel: the id of its checkbox ends with it. */
    function profileOfRow(row) {
        const input = row.querySelector('input[id]');
        const found = /_input_(\d+)$/.exec(input ? input.id : '');
        return found ? parseInt(found[1], 10) : null;
    }

    /** Whether the pointer is on the lower half of the row. */
    function isLowerHalf(row, clientY) {
        const box = row.getBoundingClientRect();
        return clientY > box.top + box.height / 2;
    }

    const AclBoardController = KanbanController.extend({
        start: function () {
            const self = this;
            return this._super.apply(this, arguments).then(function () {
                self._bindPanelOrder();
            });
        },

        /**
         * A dragged column: the server keeps the order of the whole map, also
         * of the profiles this board does not show.
         * @override
         */
        _resequenceColumns: function (ids) {
            const state = this.model.get(this.handle, {raw: true});
            if (state.groupedBy[0] !== 'profile_id') {
                return this._super.apply(this, arguments);
            }
            return this._saveProfileOrder(ids);
        },

        /**
         * A card dropped on another profile: once saved, the whole board is
         * read again. The profile may have had that group already, and the
         * figures of the left panel change.
         * @override
         */
        _onAddRecordToColumn: function (ev) {
            const self = this;
            this.alive(this.model.moveRecord(ev.data.record.db_id, ev.target.db_id, this.handle))
                .then(function () {
                    self._readAgain();
                })
                .guardedCatch(this.reload.bind(this));
        },

        /** No extension has this action: it only reads the left panel and the
         *  board again. */
        _readAgain: function () {
            this.searchModel.dispatch('aclBoardChanged');
        },

        _saveProfileOrder: function (ids) {
            const self = this;
            return this._rpc({
                model: 'acl.profile',
                method: 'board_resequence',
                args: [ids],
            }).then(function () {
                self._readAgain();
            });
        },

        _clearPanelMarks: function () {
            this.$('.o_acl_drop_before, .o_acl_drop_after')
                .removeClass('o_acl_drop_before o_acl_drop_after');
        },

        /** The rows of the left panel are dragged up and down. */
        _bindPanelOrder: function () {
            const self = this;
            this.$el.on('mouseover.acl_order', PANEL_ROW, function () {
                if (profileOfRow(this)) {
                    this.setAttribute('draggable', 'true');
                    this.setAttribute('title', _t("Drag to change the order of the profiles"));
                }
            });
            this.$el.on('dragstart.acl_order', PANEL_ROW, function (ev) {
                const transfer = ev.originalEvent.dataTransfer;
                transfer.setData(PROFILE_TYPE, String(profileOfRow(this)));
                transfer.effectAllowed = 'move';
            });
            this.$el.on('dragover.acl_order', PANEL_ROW, function (ev) {
                const transfer = ev.originalEvent.dataTransfer;
                if (Array.from(transfer.types || []).indexOf(PROFILE_TYPE) === -1) {
                    return;
                }
                ev.preventDefault();
                transfer.dropEffect = 'move';
                self._clearPanelMarks();
                this.classList.add(isLowerHalf(this, ev.originalEvent.clientY)
                    ? 'o_acl_drop_after' : 'o_acl_drop_before');
            });
            this.$el.on('dragend.acl_order', PANEL_ROW, this._clearPanelMarks.bind(this));
            this.$el.on('drop.acl_order', PANEL_ROW, function (ev) {
                const moved = parseInt(ev.originalEvent.dataTransfer.getData(PROFILE_TYPE), 10);
                const target = profileOfRow(this);
                self._clearPanelMarks();
                if (!moved || !target) {
                    return;
                }
                ev.preventDefault();
                if (moved === target) {
                    return;
                }
                const ids = self.$(PANEL_ROW).toArray().map(profileOfRow).filter(function (id) {
                    return id && id !== moved;
                });
                const after = isLowerHalf(this, ev.originalEvent.clientY) ? 1 : 0;
                ids.splice(ids.indexOf(target) + after, 0, moved);
                self._saveProfileOrder(ids);
            });
        },
    });

    const AclBoardRenderer = KanbanRenderer.extend({
        _renderView: function () {
            const self = this;
            const rendered = this._super.apply(this, arguments);
            const context = this.state.context || {};
            const header = this._rpc({
                model: 'acl.map',
                method: 'board_header',
                args: [context.acl_board_map_id || false],
            });
            const exempt = this.state.model === 'acl.profile.member' ? this._rpc({
                model: 'acl.profile.member',
                method: 'board_exempt_users',
                args: [],
            }) : Promise.resolve([]);
            return Promise.all([rendered, header, exempt]).then(function (result) {
                self._renderHeader(result[1]);
                self._renderExempt(result[2]);
            });
        },

        _renderHeader: function (map) {
            if (!map || !this.state.groupedBy.length) {
                return;
            }
            const self = this;
            const $column = $('<div>', {class: 'o_acl_map_column'});
            $column.append($('<div>', {
                class: 'o_acl_kind text-muted text-uppercase small',
                text: _t("Permission map"),
            }));
            const $name = $('<a>', {class: 'o_acl_map_name', text: map.name});
            $name.on('click', function () {
                self.do_action({
                    type: 'ir.actions.act_window',
                    res_model: 'acl.map',
                    res_id: map.id,
                    views: [[false, 'form']],
                });
            });
            $column.append($name);
            $column.append($('<span>', {
                class: 'o_acl_force_chip ' + (map.in_force ? 'o_acl_force_on' : 'o_acl_force_off'),
                text: map.state,
            }));
            this.$el.prepend($column);
        },

        _renderExempt: function (users) {
            if (!users.length || !this.state.groupedBy.length) {
                return;
            }
            const self = this;
            const $column = $('<div>', {
                class: 'o_acl_exempt_column',
                title: _t("Odoo decides who is exempt, in Settings → Users → Access rights. Drag a card onto a profile to put the person in it: only See confidential information follows the profile."),
            });
            $column.append($('<div>', {
                class: 'o_acl_exempt_title',
                text: _t("Exempt users") + ' (' + users.length + ')',
            }));
            users.forEach(function (user) {
                // attr(), not a property of $('<div>', {...}): there jQuery calls
                // the method of that name, and jQuery UI has a draggable().
                const $card = $('<div>', {class: 'o_acl_exempt_card'}).attr('draggable', 'true');
                $card.on('dragstart', function (ev) {
                    ev.originalEvent.dataTransfer.setData(EXEMPT_TYPE, String(user.id));
                    ev.originalEvent.dataTransfer.effectAllowed = 'move';
                });
                $card.append($('<strong>', {text: user.name}));
                $card.append($('<div>', {class: 'text-muted small', text: user.reason}));
                $card.on('click', function () {
                    self.do_action({
                        type: 'ir.actions.act_window',
                        res_model: 'res.users',
                        res_id: user.id,
                        views: [[false, 'form']],
                    });
                });
                $column.append($card);
            });
            this.$el.append($column);
            this._bindExemptDrop();
        },

        /**
         * An exempt card dropped on a profile column puts that person in the
         * profile (a person already in the map moves). Only the key of the
         * confidential information follows the profile for them.
         */
        _bindExemptDrop: function () {
            const self = this;
            this.$el.off('.acl_exempt');
            this.$el.on('dragover.acl_exempt', '.o_kanban_group', function (ev) {
                const types = Array.from(ev.originalEvent.dataTransfer.types || []);
                if (types.indexOf(EXEMPT_TYPE) !== -1 && self._exemptProfileOf(this)) {
                    ev.preventDefault();
                    ev.originalEvent.dataTransfer.dropEffect = 'move';
                }
            });
            this.$el.on('drop.acl_exempt', '.o_kanban_group', function (ev) {
                const userId = parseInt(ev.originalEvent.dataTransfer.getData(EXEMPT_TYPE), 10);
                const profileId = self._exemptProfileOf(this);
                if (!userId || !profileId) {
                    return;
                }
                ev.preventDefault();
                self._rpc({
                    model: 'acl.profile.member',
                    method: 'create',
                    args: [{profile_id: profileId, user_id: userId}],
                }).then(function () {
                    self.trigger_up('reload');
                });
            });
        },

        _exemptProfileOf: function (element) {
            const column = (this.widgets || []).find(function (widget) {
                return widget.$el && widget.$el[0] === element;
            });
            const value = column && column.id;
            return Number.isInteger(value) ? value : null;
        },
    });

    const AclBoardView = KanbanView.extend({
        config: _.extend({}, KanbanView.prototype.config, {
            Controller: AclBoardController,
            Renderer: AclBoardRenderer,
        }),
    });

    viewRegistry.add('acl_board', AclBoardView);
});
