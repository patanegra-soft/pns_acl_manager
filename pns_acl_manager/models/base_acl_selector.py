# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Selectors at runtime: no master form, only the listed fields, also when
grouping and exporting."""

from odoo import api, models

from ..utils.readable import field_of, specs

# How the grouping methods name their spec arguments, in every series.
GROUP_ARGS = ('fields', 'groupby', 'aggregates')


class Base(models.AbstractModel):
    _inherit = 'base'

    def get_formview_action(self, access_uid=None):
        self.env['acl.selector']._assert_master_form_allowed(self._name)
        return super().get_formview_action(access_uid=access_uid)

    @api.model
    def fields_view_get(self, view_id=None, view_type='form', toolbar=False,
                        submenu=False):
        # Odoo 14 to 16
        if view_type == 'form':
            self.env['acl.selector']._assert_master_form_allowed(self._name)
        return super().fields_view_get(
            view_id=view_id, view_type=view_type,
            toolbar=toolbar, submenu=submenu,
        )

    @api.model
    def get_view(self, view_id=None, view_type='form', **options):
        # Odoo 17 and later
        if view_type == 'form':
            self.env['acl.selector']._assert_master_form_allowed(self._name)
        return super().get_view(view_id=view_id, view_type=view_type, **options)

    def _acl_readable(self):
        return self.env['acl.selector']._readable_for_user(self._name)

    @api.model
    def fields_get(self, allfields=None, attributes=None):
        res = super().fields_get(allfields=allfields, attributes=attributes)
        readable = self._acl_readable()
        return {name: info for name, info in res.items() if name in readable}

    def read(self, fields=None, load='_classic_read'):
        fields = self._acl_readable().keep(fields, self)
        return super().read(fields=fields, load=load)

    @api.model
    def search_read(self, domain=None, fields=None, offset=0, limit=None,
                    order=None, **read_kwargs):
        fields = self._acl_readable().keep(fields, self)
        return super().search_read(
            domain=domain, fields=fields, offset=offset, limit=limit,
            order=order, **read_kwargs
        )

    def export_data(self, fields_to_export):
        """Exporting reads values without ``read``: the same fields only.
        ``partner_id/name`` is the field ``partner_id``; ``.id`` is ``id``."""
        self.env['acl.selector']._check_readable(self, [
            path.split('/')[0].lstrip('.') for path in fields_to_export
        ])
        return super().export_data(fields_to_export)

    def _acl_check_groups(self, args, kwargs):
        """Group-by and aggregate fields, whatever the series calls them."""
        named = [kwargs.get(key, ()) for key in GROUP_ARGS]
        self.env['acl.selector']._check_readable(self, [
            field_of(spec) for value in (*args[:2], *named) for spec in specs(value)
        ])

    @api.model
    def _read_group_raw(self, domain, fields, groupby, *args, **kwargs):
        # Odoo 14 to 16: every grouping (lists, pivot, graph, progress bars).
        # Without columns Odoo sums every stored field: only theirs.
        fields = self._acl_readable().fill(fields, self)
        self._acl_check_groups((fields, groupby), kwargs)
        return super()._read_group_raw(domain, fields, groupby, *args, **kwargs)

    @api.model
    def _read_group(self, domain, *args, **kwargs):
        # Odoo 16 (fields, groupby) and 17 and later (groupby, aggregates).
        self._acl_check_groups(args, kwargs)
        return super()._read_group(domain, *args, **kwargs)
