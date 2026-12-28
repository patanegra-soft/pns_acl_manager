# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Confidential accounts: a map lists them; in force, only the group reads."""

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from odoo.addons.pns_base.utils.compat import USER_GROUPS_FIELD
from odoo.addons.pns_acl_manager.utils import map_io


class _Job:
    """Stands for ``pns.progress.job`` in a worker called directly."""

    def step(self, progress, label):
        return True


@tagged('post_install', '-at_install', 'pns_acl_manager')
class TestAclConfidential(TransactionCase):

    def setUp(self):
        super().setUp()
        if 'account.move.line' not in self.env:
            self.skipTest('Accounting is not installed.')
        # In the company the people below are made in: Odoo shows nobody
        # another company's entries, key or not.
        # And on an account that is no default account of a company: hiding
        # that one is refused (test_a_list_that_would_hide_a_company).
        Confidential = self.env['acl.confidential.account']
        line = self.env['account.move.line']
        tried = set()
        for candidate in self.env['account.move.line'].sudo().search(
            [('account_id', '!=', False), ('company_id', '=', self.env.company.id)],
            limit=500,
        ):
            code = candidate.account_id.code
            if code in tried:
                continue
            tried.add(code)
            try:
                Confidential._check_companies([code])
            except UserError:
                continue
            line = candidate
            break
        if not line:
            self.skipTest('No journal item to hide.')
        self.code = line.account_id.code
        self.line = line
        reader = (
            self.env.ref('account.group_account_readonly', raise_if_not_found=False)
            or self.env.ref('account.group_account_invoice')
        )
        internal = self.env.ref('base.group_user')
        self.see = self.env.ref('pns_acl_manager.group_confidential')
        suffix = self.env.cr.dbname
        Users = self.env['res.users'].sudo().with_context(pns_skip_source_required=True)

        def person(name, login, groups):
            return Users.create({
                'name': name,
                'login': '%s-%s@example.com' % (login, suffix),
                USER_GROUPS_FIELD: [(6, 0, (internal | reader | groups).ids)],
            })

        self.juan = person('Juan Pérez', 'juan-conf', self.env['res.groups'])
        self.ana = person('Ana Gómez', 'ana-conf', self.see)
        self.Map = self.env['acl.map']

    def _map(self, name, codes=()):
        return self.Map.create({
            'name': name,
            'confidential_account_ids': [(0, 0, {'code': code}) for code in codes],
        })

    def _lines(self, user):
        return self.env['account.move.line'].with_user(user).search_count(
            [('account_id.code', '=', self.code)],
        )

    def _move(self, user):
        return self.env['account.move'].with_user(user).search_count(
            [('id', '=', self.line.move_id.id)],
        )

    def test_only_the_group_reads_them(self):
        self.assertTrue(self._lines(self.juan))
        self._map('ACME confidential', [self.code])._put_in_force()
        self.assertEqual(self._lines(self.juan), 0, 'Its journal items go.')
        self.assertEqual(self._move(self.juan), 0, 'The entry that has one goes.')
        self.assertTrue(self._lines(self.ana), 'The group reads them.')
        self.assertTrue(self._move(self.ana))
        Account = self.env['account.account']
        self.assertEqual(
            Account.with_user(self.juan).search_count([('code', '=', self.code)]), 0,
            'For the others the account is not there.',
        )
        self.assertTrue(Account.with_user(self.ana).search_count([('code', '=', self.code)]))
        journal = self.env['account.journal'].sudo().search(
            [('default_account_id', '=', self.line.account_id.id)], limit=1,
        )
        if journal:
            Journal = self.env['account.journal']
            self.assertFalse(Journal.with_user(self.juan).search_count([('id', '=', journal.id)]),
                             'Nor the journal that uses it.')
            self.assertTrue(Journal.with_user(self.ana).search_count([('id', '=', journal.id)]))
        self._map('ACME none')._put_in_force()
        self.assertTrue(self._lines(self.juan), 'A map without any takes them away.')
        self.assertFalse(self.env['acl.confidential.account']._rules())

    def test_a_code_covers_how_codes_start(self):
        # The shortest start that hides no company of this database: a
        # start that would is refused (test_a_list_that_would_hide_a_company).
        Confidential = self.env['acl.confidential.account']
        start = None
        for size in range(2, len(self.code)):
            try:
                Confidential._check_companies([self.code[:size]])
            except UserError:
                continue
            start = self.code[:size]
            break
        if not start:
            self.skipTest('Every start of %s hides a company here.' % self.code)
        self._map('ACME start', [start])._put_in_force()
        self.assertEqual(self._lines(self.juan), 0)

    def test_change_on_the_map_in_force_is_pending(self):
        acl_map = self._map('ACME map')
        acl_map._put_in_force()
        self.assertEqual(acl_map.confidential_pending_count, 0)
        acl_map.confidential_account_ids = [(0, 0, {'code': self.code})]
        (getattr(acl_map, 'invalidate_recordset', None) or acl_map.invalidate_cache)()
        self.assertEqual(acl_map.confidential_pending_count, 1)
        self.assertTrue(self._lines(self.juan), 'Nothing is written until applied.')
        acl_map._put_in_force()
        (getattr(acl_map, 'invalidate_recordset', None) or acl_map.invalidate_cache)()
        self.assertEqual(acl_map.confidential_pending_count, 0)
        self.assertEqual(self._lines(self.juan), 0)

    def test_nobody_holding_the_group_is_told(self):
        acl_map = self._map('ACME blind', [self.code])
        self.assertEqual(acl_map.confidential_viewer_count, 0)

    def test_a_code_is_a_code(self):
        with self.assertRaises(ValidationError):
            self._map('ACME bad', ['62%'])

    def test_copy_export_import_and_history_carry_them(self):
        from odoo.addons.pns_acl_manager.utils import acl_state, map_io
        acl_map = self._map('ACME source', [self.code])
        acl_map.confidential_account_ids.note = 'Management'
        twin = acl_map.copy()
        self.assertEqual(twin.confidential_account_ids.mapped('code'), [self.code])
        data = map_io.export_map(acl_map)
        exported = data['confidential_accounts']
        self.assertEqual(exported[0]['code'], self.code)
        self.assertEqual(exported[0]['note'], 'Management')
        self.assertTrue(exported[0]['accounts'], 'What it covers goes along.')
        self.assertNotIn('…', exported[0]['accounts'], 'All of it, not cut.')
        # An old file names codes only; one is no code at all.
        exported.append('9999999')
        exported.append('62%')
        imported = map_io.Importer(self.env).run(data)
        self.assertEqual(
            sorted(imported.acl_map.confidential_account_ids.mapped('code')),
            sorted([self.code, '9999999']),
        )
        self.assertTrue(any('62%' in w for w in imported.warnings))
        acl_map._put_in_force()
        state = acl_state.capture(self.env)
        self.assertEqual(state['confidential_accounts'], [self.code])
        names = {rule['name'] for rule in state['rules']}
        self.assertFalse(
            set(self.env['acl.confidential.account']._rules().mapped('name')) & names,
            'Its rules are the confidential accounts, not rules made by hand.',
        )


@tagged('post_install', '-at_install', 'pns_acl_manager')
class TestAclConfidentialPartner(TransactionCase):
    """Confidential contacts: a company and its contacts, gone for the rest."""

    def setUp(self):
        super().setUp()
        internal = self.env.ref('base.group_user')
        self.see = self.env.ref('pns_acl_manager.group_confidential')
        suffix = self.env.cr.dbname
        Users = self.env['res.users'].sudo().with_context(pns_skip_source_required=True)

        def person(name, login, groups):
            return Users.create({
                'name': name,
                'login': '%s-%s@example.com' % (login, suffix),
                USER_GROUPS_FIELD: [(6, 0, (internal | groups).ids)],
            })

        self.juan = person('Juan Pérez', 'juan-cp', self.env['res.groups'])
        self.ana = person('Ana Gómez', 'ana-cp', self.see)
        Partner = self.env['res.partner'].sudo()
        self.acme = Partner.create({
            'name': 'ACME Inversiones Ejemplo SL', 'is_company': True, 'ref': 'ACL-CONF-ACME-1',
        })
        self.contact = Partner.create({'name': 'Luis Ejemplo', 'parent_id': self.acme.id})

    def _map(self, name, partners=()):
        return self.env['acl.map'].create({
            'name': name,
            'confidential_partner_ids': [(0, 0, {'partner_id': p.id}) for p in partners],
        })

    def _sees(self, user, partner):
        return self.env['res.partner'].with_user(user).search_count([('id', '=', partner.id)])

    def test_the_contact_and_its_contacts_go(self):
        self.assertTrue(self._sees(self.juan, self.acme))
        self._map('ACME hidden', self.acme)._put_in_force()
        self.assertFalse(self._sees(self.juan, self.acme), 'For the others it is not there.')
        self.assertFalse(self._sees(self.juan, self.contact), 'Nor its contacts.')
        later = self.env['res.partner'].sudo().create(
            {'name': 'Marta Ejemplo', 'parent_id': self.acme.id},
        )
        self.assertFalse(self._sees(self.juan, later), 'Nor those added later.')
        self.assertTrue(self._sees(self.ana, self.contact), 'The key reads them.')
        self._map('ACME shown')._put_in_force()
        self.assertTrue(self._sees(self.juan, self.acme))
        self.assertFalse(self.env['acl.confidential.partner']._rules())

    def test_an_admin_without_the_key_exports_the_map(self):
        """Settings administrators are exempt: they may not hold the key."""
        Users = self.env['res.users'].sudo().with_context(pns_skip_source_required=True)
        admin = Users.create({
            'name': 'Marta Ejemplo', 'login': 'marta-cp-%s@example.com' % self.env.cr.dbname,
            USER_GROUPS_FIELD: [(6, 0, (
                self.env.ref('base.group_user') | self.env.ref('base.group_system')
            ).ids)],
        })
        acl_map = self._map('ACME hidden', self.acme)
        acl_map._put_in_force()
        self.assertFalse(self._sees(admin, self.acme))
        data = map_io.export_map(acl_map.with_user(admin))
        self.assertEqual(
            [entry['ref'] for entry in data['confidential_partners']], ['ACL-CONF-ACME-1'],
        )

    def test_own_company_and_people_who_log_in_cannot_be_hidden(self):
        with self.assertRaises(ValidationError):
            self._map('ACME own', self.env.company.partner_id)
        with self.assertRaises(ValidationError):
            self._map('ACME user', self.juan.partner_id)

    def test_pending_copy_export_import_and_history(self):
        from odoo.addons.pns_acl_manager.utils import acl_state, map_io
        acl_map = self._map('ACME map')
        acl_map._put_in_force()
        acl_map.confidential_partner_ids = [(0, 0, {'partner_id': self.acme.id, 'note': 'Loan'})]
        (getattr(acl_map, 'invalidate_recordset', None) or acl_map.invalidate_cache)()
        self.assertEqual(acl_map.confidential_pending_count, 1)
        self.assertEqual(acl_map.copy().confidential_partner_ids.partner_id, self.acme)
        data = map_io.export_map(acl_map)
        self.assertEqual(data['confidential_partners'][0]['ref'], 'ACL-CONF-ACME-1')
        self.assertEqual(data['confidential_partners'][0]['note'], 'Loan')
        data['confidential_partners'].append({'name': 'Nadie Ejemplo SL'})
        imported = map_io.Importer(self.env).run(data)
        self.assertEqual(imported.acl_map.confidential_partner_ids.partner_id, self.acme,
                         imported.warnings)
        self.assertTrue(any('Nadie Ejemplo SL' in w for w in imported.warnings))
        acl_map._put_in_force()
        state = acl_state.capture(self.env)
        self.assertEqual([p['id'] for p in state['confidential_partners']], [self.acme.id])
        names = {rule['name'] for rule in state['rules']}
        self.assertFalse(
            set(self.env['acl.confidential.partner']._rules().mapped('name')) & names,
        )


@tagged('post_install', '-at_install', 'pns_acl_manager')
class TestAclConfidentialModels(TransactionCase):
    """The models that hold a contact or an account are read from the
    fields installed, not from a list; a module installed later follows."""

    def setUp(self):
        super().setUp()
        from odoo.addons.pns_acl_manager.models import (
            acl_confidential_account as accounts,
            acl_confidential_partner as partners,
        )
        self.accounts = accounts
        self.partners = partners
        internal = self.env.ref('base.group_user')
        Users = self.env['res.users'].sudo().with_context(pns_skip_source_required=True)
        self.juan = Users.create({
            'name': 'Juan Pérez', 'login': 'juan-cm-%s@example.com' % self.env.cr.dbname,
            USER_GROUPS_FIELD: [(6, 0, internal.ids)],
        })
        self.acme = self.env['res.partner'].sudo().create({
            'name': 'ACME Fondos Ejemplo SL', 'is_company': True,
        })
        self.Confidential = self.env['acl.confidential.partner']

    def _map(self, name, partners=()):
        return self.env['acl.map'].create({
            'name': name,
            'confidential_partner_ids': [(0, 0, {'partner_id': p.id}) for p in partners],
        })

    def test_every_model_that_names_a_contact_gets_a_rule(self):
        plan = self.partners.targets(self.env)
        models = {name for name, _legs in plan}
        self.assertIn('res.partner', models)
        for name in models:
            Model = self.env[name]
            self.assertFalse(Model._transient, 'No wizard: %s' % name)
            self.assertNotEqual(Model._original_module, 'pns_acl_manager',
                                'Not its own lists: %s' % name)
        self.assertNotIn('acl.confidential.partner', models,
                         'Hiding its own list would stop exporting the map.')
        # Every stored many2one to a contact on a stored model is there.
        for name in self.env.registry.models:
            Model = self.env[name]
            if Model._abstract or Model._transient or Model._original_module == 'pns_acl_manager':
                continue
            for fname, field in Model._fields.items():
                if (field.type == 'many2one' and field.comodel_name == 'res.partner'
                        and field.store and fname not in Model._inherits.values()):
                    self.assertIn(name, models, '%s.%s names a contact' % (name, fname))
        self._map('ACME hidden', self.acme)._put_in_force()
        rules = self.Confidential._rules().mapped('model_id.model')
        self.assertEqual(sorted(rules), sorted(models - {'res.company'}),
                         'One rule per model; none on the company, never hidden.')

    def test_a_record_that_points_at_the_contact_goes(self):
        if 'mail.message' not in self.env:
            self.skipTest('No messages here.')
        message = self.env['mail.message'].sudo().create({
            'body': 'Ejemplo', 'author_id': self.acme.id,
            'model': 'res.partner', 'res_id': self.acme.id,
            'message_type': 'comment',
        })
        Message = self.env['mail.message'].with_user(self.juan)
        self.assertTrue(Message.search_count([('id', '=', message.id)]))
        self._map('ACME hidden', self.acme)._put_in_force()
        self.assertFalse(Message.search_count([('id', '=', message.id)]),
                         'Not in the old list, hidden all the same.')

    def test_rules_that_drift_are_written_again_when_odoo_starts(self):
        self._map('ACME hidden', self.acme)._put_in_force()
        self.assertFalse(self.Confidential._resync_if_drifted(), 'In place: nothing to do.')
        # As if a module that names a contact had been installed since.
        self.Confidential._rules()[:1].unlink()
        self.assertTrue(self.Confidential._resync_if_drifted())
        self.assertTrue(self.Confidential._in_place([self.acme.id]))
        # A rule changed by hand is put back too.
        rule = self.Confidential._rules()[:1]
        rule.domain_force = '[]'
        self.assertTrue(self.Confidential._resync_if_drifted())
        self.assertTrue(self.Confidential._in_place([self.acme.id]))

    def test_counting_says_what_is_hidden_model_by_model(self):
        acl_map = self._map('ACME hidden', self.acme)
        rows = acl_map._hidden_rows()
        partner = [row for row in rows if row['model'] == 'res.partner']
        self.assertEqual(partner and partner[0]['count'], 1)
        self.assertEqual(partner[0]['kind'], 'partner')
        self.assertFalse([row for row in rows if row['kind'] == 'account'], 'No account listed.')
        summary = self.env['acl.map']._count_job(_Job(), acl_map.id)
        self.assertTrue(summary['table']['rows'])
        self.assertNotIn('confidential_partner_hidden', acl_map._fields, 'Nothing kept.')

    def test_putting_in_force_counts_before_the_last_button(self):
        acl_map = self._map('ACME hidden', self.acme)
        wizard = self.env['acl.force.wizard'].create({'map_id': acl_map.id})
        if wizard.step == 'hand':
            for case in wizard.case_ids.filtered(lambda c: not c.choice_id):
                case.choice_id = case.option_ids.filtered(lambda o: o.key == 'add_extra')
            action = wizard.action_next()
        else:
            action = wizard._show_plan()
        self.assertEqual(action['tag'], 'pns_progress_dialog', 'Counted in the background.')
        self.assertEqual(wizard.step, 'plan')
        self.assertIn('res.partner', wizard.hidden_ids.mapped('model'))
        self.assertEqual(wizard._reopen_last()['res_id'], wizard.id)

    def test_a_list_that_would_hide_a_company_is_refused(self):
        if 'account.account' not in self.env:
            self.skipTest('Accounting is not installed.')
        company = self.env.company.sudo()
        code = None
        for name, legs in self.accounts.targets(self.env):
            if name != 'res.company':
                continue
            for path, _keep in legs:
                account = company[path.split('.')[0]]
                if account and len(account) == 1:
                    code = account.code
                    break
        if not code:
            self.skipTest('The company has no default account.')
        acl_map = self.env['acl.map'].create({
            'name': 'ACME company account',
            'confidential_account_ids': [(0, 0, {'code': code})],
        })
        with self.assertRaises(UserError):
            acl_map._put_in_force()
        self.assertFalse(self.env['acl.confidential.account']._rules())
