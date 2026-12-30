# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Log: what happened, never what a map held. One chip per kind."""

from odoo import api, fields, models
from odoo.tools import html_escape as escape


class AclEvent(models.Model):
    _name = 'acl.event'
    _description = 'Log'
    _order = 'id desc'
    _rec_name = 'summary'

    event_type = fields.Selection(
        [
            ('snapshot', 'Snapshot'),
            ('create', 'Map created'),
            ('copy', 'Map copied'),
            ('history_copy', 'History copied onto a map'),
            ('put_in_force', 'Put in force'),
            ('apply', 'Pending changes applied'),
            ('discard', 'Changes undone'),
            ('accept', 'Changes accepted'),
            ('export', 'Exported'),
            ('import', 'Imported'),
            ('delete', 'Map deleted'),
            ('member_move', 'Person moved'),
            ('group_move', 'Group moved'),
        ],
        string='Kind',
        required=True,
        readonly=True,
        index=True,
    )
    summary = fields.Char(string='What happened', required=True, readonly=True)
    map_id = fields.Many2one(
        'acl.map', string='Permission map', readonly=True,
        ondelete='set null', index=True,
    )
    map_name = fields.Char(
        string='Map name', readonly=True,
        help='Kept so the log still reads after the map is deleted.',
    )
    history_id = fields.Many2one(
        'acl.history', string='History', readonly=True, ondelete='set null',
    )
    user_id = fields.Many2one(
        'res.users', string='User', readonly=True, ondelete='set null',
    )
    group_id = fields.Many2one(
        'res.groups', string='Group', readonly=True, ondelete='set null',
    )
    chip_html = fields.Html(
        string='Chip', compute='_compute_chip_html', sanitize=False,
    )

    # The one place that says how each kind looks: (background, text, icon).
    # The label is the kind itself, translated.
    _CHIPS = {
        'snapshot': ('#1565c0', '#ffffff', 'fa-camera'),
        'create': ('#546e7a', '#ffffff', 'fa-plus'),
        'copy': ('#6a1b9a', '#ffffff', 'fa-clone'),
        'history_copy': ('#00838f', '#ffffff', 'fa-history'),
        'put_in_force': ('#2e7d32', '#ffffff', 'fa-bolt'),
        'apply': ('#558b2f', '#ffffff', 'fa-check'),
        'discard': ('#ad1457', '#ffffff', 'fa-undo'),
        'accept': ('#00695c', '#ffffff', 'fa-thumbs-up'),
        'export': ('#455a64', '#ffffff', 'fa-download'),
        'import': ('#5d4037', '#ffffff', 'fa-upload'),
        'delete': ('#c62828', '#ffffff', 'fa-trash'),
        'member_move': ('#ef6c00', '#ffffff', 'fa-user'),
        'group_move': ('#f9a825', '#212121', 'fa-users'),
    }

    @api.depends('event_type')
    @api.depends_context('lang')
    def _compute_chip_html(self):
        labels = dict(self._fields['event_type']._description_selection(self.env))
        for event in self:
            event.chip_html = self._chip(event.event_type, labels)

    @api.model
    def _chip(self, kind, labels):
        if kind not in self._CHIPS:
            return ''
        background, color, icon = self._CHIPS[kind]
        return (
            '<span class="o_acl_chip" style="background:%s;color:%s;">'
            '<i class="fa %s" aria-hidden="true"></i> %s</span>'
        ) % (background, color, icon, escape(labels.get(kind, kind)))

    @api.model
    def _log(self, kind, summary, acl_map=None, history=None, user=None,
             group=None):
        return self.sudo().create({
            'event_type': kind,
            'summary': summary,
            'map_id': acl_map.id if acl_map else False,
            'map_name': acl_map.name if acl_map else False,
            'history_id': history.id if history else False,
            'user_id': user.id if user else False,
            'group_id': group.id if group else False,
        })
