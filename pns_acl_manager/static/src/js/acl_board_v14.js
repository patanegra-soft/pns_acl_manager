/**
 * Users and Groups boards (Odoo 14). A first column says which map the
 * board shows and whether it is in force. The Users board also has a last
 * column with the exempt users; it only reads: Odoo decides who is exempt,
 * and it is changed in Settings, not here.
 *
 * SPDX-License-Identifier: Apache-2.0
 * Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
 */
odoo.define('pns_acl_manager.acl_board', function (require) {
    "use strict";

    const KanbanRenderer = require('web.KanbanRenderer');
    const KanbanView = require('web.KanbanView');
    const viewRegistry = require('web.view_registry');
    const { _t } = require('web.core');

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
                title: _t("Odoo decides who is exempt. It is changed in Settings → Users → Access rights, not here."),
            });
            $column.append($('<div>', {
                class: 'o_acl_exempt_title',
                text: _t("Exempt users") + ' (' + users.length + ')',
            }));
            users.forEach(function (user) {
                const $card = $('<div>', {class: 'o_acl_exempt_card'});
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
        },
    });

    const AclBoardView = KanbanView.extend({
        config: _.extend({}, KanbanView.prototype.config, {
            Renderer: AclBoardRenderer,
        }),
    });

    viewRegistry.add('acl_board', AclBoardView);
});
