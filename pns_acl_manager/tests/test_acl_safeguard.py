# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Safeguards: off by default; on narrows one group, the others keep all."""

import base64
import json
from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged

from odoo.addons.pns_acl_manager.models import acl_safeguard
from odoo.addons.pns_acl_manager.utils import acl_state, map_io
from odoo.addons.pns_base.utils.compat import USER_GROUPS_FIELD


@tagged('post_install', '-at_install', 'pns_acl_manager')
class TestAclSafeguard(TransactionCase):

    def setUp(self):
        super().setUp()
        suffix = self.env.cr.dbname
        Group = self.env['res.groups']
        internal = self.env.ref('base.group_user')
        self.narrow = Group.create({'name': 'ACME narrow %s' % suffix})
        Users = self.env['res.users'].sudo().with_context(pns_skip_source_required=True)

        def person(name, login, groups):
            return Users.create({
                'name': name,
                'login': '%s-%s@example.com' % (login, suffix),
                USER_GROUPS_FIELD: [(6, 0, [internal.id] + groups.ids)],
            })

        self.juan = person('Juan Pérez', 'juan', self.narrow)
        self.ana = person('Ana Gómez', 'ana', Group)
        self.env['res.partner.category'].create({'name': 'ACME tag'})
        group_xmlid = 'pns_acl_manager.acme_narrow_%s' % self.narrow.id
        self.env['ir.model.data'].create({
            'module': 'pns_acl_manager',
            'name': group_xmlid.split('.')[1],
            'model': 'res.groups',
            'res_id': self.narrow.id,
        })
        self.entry = {
            'acme_tags': {
                'model': 'res.partner.category',
                'group': group_xmlid,
                'domain': "[('id', '=', 0)]",
            },
            'acme_missing': {
                'model': 'acme.not.installed',
                'group': group_xmlid,
                'domain': '[]',
            },
        }
        patcher = patch.object(acl_safeguard, 'CATALOG', self.entry)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.Safeguard = self.env['acl.safeguard']
        self.Safeguard._sync_catalog()

    def _tags(self, user):
        return self.env['res.partner.category'].with_user(user).search_count([])

    def _map(self, name, safeguards=None):
        return self.env['acl.map'].create({
            'name': name,
            'safeguard_ids': [(6, 0, (safeguards or self.Safeguard).ids)],
        })

    def test_comes_off_and_narrows_only_its_group(self):
        safeguard = self.Safeguard.search([('code', '=', 'acme_tags')])
        self.assertFalse(safeguard.enabled, 'Off by default.')
        self.assertTrue(self._tags(self.juan))
        # An empty map manages no group: putting it in force moves nobody.
        self._map('ACME on', safeguard)._put_in_force()
        self.assertTrue(safeguard.enabled)
        self.assertTrue(safeguard.rule_ids)
        self.assertEqual(self._tags(self.juan), 0, 'Its group is narrowed.')
        self.assertTrue(self._tags(self.ana),
                        'What every internal user reads is not undone.')
        rules = safeguard.rule_ids
        self._map('ACME off')._put_in_force()
        self.assertFalse(safeguard.enabled, 'A map without it turns it off.')
        self.assertFalse(rules.exists(), 'Off deletes its rules.')
        self.assertTrue(self._tags(self.juan))

    def test_another_group_keeps_its_own_limit(self):
        """On Odoo 14 to 19 the rules of a person's groups add up: a "keep
        all" rule for the other groups would undo a limit they had."""
        Tag = self.env['res.partner.category']
        limited = self.env['res.groups'].create({
            'name': 'ACME limited %s' % self.env.cr.dbname,
        })
        model = self.env['ir.model']._get(Tag._name)
        self.env['ir.model.access'].create({
            'name': 'ACME limited tags', 'model_id': model.id,
            'group_id': limited.id, 'perm_read': True,
        })
        self.env['ir.rule'].create({
            'name': 'ACME limited tags', 'model_id': model.id,
            'groups': [(6, 0, limited.ids)],
            'domain_force': "[('name', '=', 'ACME tag')]",
        })
        limited_user = self.env['res.users'].sudo().with_context(
            pns_skip_source_required=True,
        ).create({
            'name': 'ACME limited user',
            'login': 'limited-%s@example.com' % self.env.cr.dbname,
            USER_GROUPS_FIELD: [(6, 0, [self.env.ref('base.group_user').id, limited.id])],
        })
        before = self._tags(limited_user)
        safeguard = self.Safeguard.search([('code', '=', 'acme_tags')])
        self._map('ACME limit', safeguard)._put_in_force()
        self.assertEqual(self._tags(self.juan), 0)
        self.assertEqual(self._tags(limited_user), before, 'A safeguard never widens.')
        self.assertFalse(safeguard.rule_ids.mapped('groups'),
                         'One rule for everybody, on every series.')

    def test_only_a_map_turns_it_on(self):
        safeguard = self.Safeguard.search([('code', '=', 'acme_tags')])
        with self.assertRaises(UserError):
            safeguard.enabled = True
        self.assertFalse(safeguard.rule_ids)

    def test_change_on_the_map_in_force_is_pending(self):
        safeguard = self.Safeguard.search([('code', '=', 'acme_tags')])
        acl_map = self._map('ACME map')
        acl_map._put_in_force()
        self.assertEqual(acl_map.safeguard_pending_count, 0)
        acl_map.safeguard_ids = [(4, safeguard.id)]
        (getattr(acl_map, 'invalidate_recordset', None) or acl_map.invalidate_cache)()
        self.assertEqual(acl_map.safeguard_pending_count, 1)
        self.assertFalse(safeguard.enabled, 'Nothing is written until applied.')
        acl_map._put_in_force()
        self.assertTrue(safeguard.enabled)

    def test_not_installed_is_never_turned_on(self):
        missing = self.Safeguard.search([('code', '=', 'acme_missing')])
        acl_map = self._map('ACME missing', missing)
        acl_map._put_in_force()
        self.assertFalse(missing.enabled)
        self.assertEqual(acl_map.safeguard_pending_count, 0)

    def test_copy_export_and_history_carry_them(self):
        safeguard = self.Safeguard.search([('code', '=', 'acme_tags')])
        acl_map = self._map('ACME source', safeguard)
        self.assertEqual(acl_map.copy().safeguard_ids, safeguard)
        data = map_io.export_map(acl_map)
        by_code = {entry['code']: entry for entry in data['safeguards']}
        exported = by_code['acme_tags']
        self.assertIs(exported['enabled'], True)
        self.assertIs(by_code['acme_missing']['enabled'], False,
                      'Off in this map is said, not left out.')
        self.assertEqual(exported['model'], 'res.partner.category')
        self.assertEqual(exported['domain'], "[('id', '=', 0)]")
        # An old file names codes only; another one filters otherwise.
        data['safeguards'].append('acme_gone')
        exported['domain'] = '[(1, "=", 1)]'
        imported = map_io.Importer(self.env).run(data)
        self.assertEqual(imported.acl_map.safeguard_ids, safeguard)
        self.assertTrue(any('acme_gone' in w for w in imported.warnings))
        self.assertTrue(any('filters otherwise' in w for w in imported.warnings))
        # Turned off in the file: the new map leaves it off.
        exported['enabled'] = False
        data['safeguards'].remove('acme_gone')
        imported = map_io.Importer(self.env).run(data)
        self.assertFalse(imported.acl_map.safeguard_ids)
        # An entry without ``enabled`` comes from an older file: it is on.
        del exported['enabled']
        imported = map_io.Importer(self.env).run(data)
        self.assertEqual(imported.acl_map.safeguard_ids, safeguard)
        # On in the file, but its model is not installed here: it is told.
        by_code['acme_missing']['enabled'] = True
        imported = map_io.Importer(self.env).run(data)
        self.assertTrue(any(
            'acme_missing' in w and 'stays off' in w for w in imported.warnings
        ))
        self.assertEqual(safeguard.domain, "[('id', '=', 0)]",
                         'The rule is the one of this instance.')
        acl_map._put_in_force()
        state = acl_state.capture(self.env)
        self.assertIn('acme_tags', state['safeguards'])
        names = {rule['name'] for rule in state['rules']}
        self.assertFalse(
            {rule.name for rule in safeguard.rule_ids} & names,
            'Its rules are the safeguard, not rules made by hand.',
        )

    def test_catalog_drives_the_rows(self):
        self.assertEqual(
            set(self.Safeguard.search([]).mapped('code')) & set(self.entry),
            set(self.entry),
        )
        missing = self.Safeguard.search([('code', '=', 'acme_missing')])
        self.assertFalse(missing.available, 'Its model is not installed.')
        del self.entry['acme_missing']
        self.Safeguard._sync_catalog()
        self.assertFalse(missing.exists(), 'Gone from the catalog, gone.')


    def test_except_says_who_is_left_out(self):
        """With it, reading the model through another group does not count."""
        Group = self.env['res.groups']
        suffix = self.env.cr.dbname
        reader, key = [
            Group.create({'name': 'ACME %s %s' % (name, suffix)}) for name in ('reader', 'key')
        ]
        self.env['ir.model.access'].create({
            'name': 'ACME reader tags',
            'model_id': self.env['ir.model']._get('res.partner.category').id,
            'group_id': reader.id, 'perm_read': True,
        })
        with self.assertRaises(ValidationError, msg='A group no module brings.'), \
                self.env.cr.savepoint():
            self._custom(except_group_ids=[(6, 0, key.ids)])
        self.env['ir.model.data'].create({
            'module': 'pns_acl_manager', 'name': 'acme_key_%s' % key.id,
            'model': 'res.groups', 'res_id': key.id,
        })
        ref = 'pns_acl_manager.acme_key_%s' % key.id
        own = self._custom(except_group_ids=[(6, 0, key.ids)])
        self.assertEqual(own.except_refs, ref)
        self.assertEqual(own.except_group_ids, key)
        self.juan.sudo().write({USER_GROUPS_FIELD: [(4, reader.id)]})
        holder = self.env['res.users'].sudo().with_context(
            pns_skip_source_required=True,
        ).create({
            'name': 'ACME holder',
            'login': 'holder-%s@example.com' % suffix,
            USER_GROUPS_FIELD: [(6, 0, [
                self.env.ref('base.group_user').id, self.narrow.id, key.id,
            ])],
        })
        self.assertTrue(self._tags(self.juan))
        # The rules alone: putting a map in force would take groups away.
        own._write_rules()
        acl_state.rules_now(self.env)
        self.assertEqual(self._tags(self.juan), 0)
        self.assertTrue(self._tags(holder), 'Whoever has the key keeps all.')
        self.assertTrue(self._tags(self.ana), 'Not of the group narrowed.')
        # It travels in the file.
        data = map_io.export_map(self._map('ACME except', own))
        entry = {e['code']: e for e in data['safeguards']}['acme_own']
        self.assertEqual(entry['except'], [ref])
        own.unlink()
        map_io.Importer(self.env).run(data)
        made = self.Safeguard.search([('code', '=', 'acme_own')])
        self.assertEqual(made.except_group_ids, key)
        made.except_refs = 'acme.not_installed'
        self.assertFalse(made.available, 'Nobody could be left out: it stays off.')

    # ── Made here ───────────────────────────────────────────────────────

    def _custom(self, **vals):
        return self.Safeguard.create(dict({
            'code': 'acme_own',
            'title': 'ACME tags hidden',
            'model_name': 'res.partner.category',
            'group_id': self.narrow.id,
            'domain': "[('id', '=', 0)]",
        }, **vals))

    def test_a_safeguard_made_here_works_like_one_brought(self):
        own = self._custom()
        self.assertFalse(own.factory)
        self.assertEqual(own.group_ref, self.entry['acme_tags']['group'],
                         'The group is kept by the id its module gives it.')
        self.assertEqual(own.name, 'ACME tags hidden')
        self.assertTrue(own.available)
        self._map('ACME own on', own)._put_in_force()
        self.assertTrue(own.enabled)
        self.assertEqual(self._tags(self.juan), 0)
        self.assertTrue(self._tags(self.ana))

    def _refused(self, msg, **vals):
        """Odoo 14 writes the row before it checks it: each try rolls back."""
        with self.assertRaises(ValidationError, msg=msg), self.env.cr.savepoint():
            self._custom(**vals)

    def test_what_a_safeguard_made_here_must_say(self):
        bare = self.env['res.groups'].create({'name': 'ACME bare %s' % self.env.cr.dbname})
        self._refused('A group no module brings.', group_id=bare.id)
        self._refused('A field the model lacks.', domain="[('acme_nothing', '=', 1)]")
        self._refused('Not a list.', domain="'acme'")
        self._refused('A code is a code.', code='ACME own')
        self._refused('It has a name.', title=False)
        self.assertTrue(self._custom(), 'Said right, it is made.')

    def test_one_brought_stays_as_brought(self):
        brought = self.Safeguard.search([('code', '=', 'acme_tags')])
        self.assertTrue(brought.factory)
        with self.assertRaises(UserError):
            brought.domain = '[]'
        with self.assertRaises(UserError):
            brought.unlink()

    def test_one_turned_on_is_turned_off_before_changing(self):
        own = self._custom()
        self._map('ACME own on', own)._put_in_force()
        with self.assertRaises(UserError):
            own.domain = '[]'
        with self.assertRaises(UserError):
            own.unlink()
        own.title = 'ACME tags hidden again'
        self._map('ACME own off')._put_in_force()
        own.domain = '[]'
        own.unlink()

    def test_a_file_brings_the_safeguards_it_describes(self):
        from odoo.addons.pns_acl_manager.utils import map_io
        own = self._custom(note='ACME why')
        acl_map = self._map('ACME own source', own)
        data = map_io.export_map(acl_map)
        entry = {e['code']: e for e in data['safeguards']}['acme_own']
        self.assertEqual(entry['description'], 'ACME why')
        self.assertIs(entry['factory'], False)
        own.unlink()
        imported = map_io.Importer(self.env).run(data)
        made = self.Safeguard.search([('code', '=', 'acme_own')])
        self.assertTrue(made, 'Made from the file.')
        self.assertEqual(made.domain, "[('id', '=', 0)]")
        self.assertEqual(made.note, 'ACME why')
        self.assertEqual(imported.acl_map.safeguard_ids, made)
        # A file entry that does not fit here is told, not made.
        made.unlink()
        entry['domain'] = "[('acme_nothing', '=', 1)]"
        imported = map_io.Importer(self.env).run(data)
        self.assertFalse(self.Safeguard.search([('code', '=', 'acme_own')]))
        self.assertTrue(any('acme_own' in w for w in imported.warnings))


@tagged('post_install', '-at_install', 'pns_acl_manager')
class TestOwnInvoices(TransactionCase):
    """Invoicing without accounting: not the whole accounting."""

    def setUp(self):
        super().setUp()
        if 'account.move' not in self.env:
            self.skipTest('Invoicing is not installed.')
        self.safeguard = self.env['acl.safeguard'].search([('code', '=', 'own_invoices')])
        self.journal = self.env['account.journal'].create({
            'name': 'ACME entries', 'code': 'ACMEE', 'type': 'general',
        })
        self.biller = self._person('biller', 'account.group_account_invoice')
        self.reader = self._person(
            'reader', 'account.group_account_invoice', 'account.group_account_readonly')
        self.admin = self._person('admin', 'account.group_account_manager')

    def _person(self, login, *refs):
        groups = [self.env.ref(ref).id for ref in ('base.group_user',) + refs]
        return self.env['res.users'].sudo().with_context(
            pns_skip_source_required=True,
        ).create({
            'name': 'ACME %s' % login,
            'login': '%s-%s@example.com' % (login, self.env.cr.dbname),
            'email': '%s@example.com' % login,
            USER_GROUPS_FIELD: [(6, 0, groups)],
        })

    def _entry(self, user):
        return self.env['account.move'].with_user(user).create({
            'move_type': 'entry', 'journal_id': self.journal.id,
        })

    def _reads(self, user, move):
        return bool(self.env['account.move'].with_user(user).search_count(
            [('id', '=', move.id)]))

    def test_only_accounting_reads_the_others(self):
        self.assertTrue(self.safeguard.available)
        self.assertFalse(self.safeguard.enabled, 'Off by default.')
        others = self._entry(self.admin)
        own = self._entry(self.biller)
        self.assertTrue(self._reads(self.biller, others), 'What Odoo does by itself.')
        self.safeguard._write_rules()
        acl_state.rules_now(self.env)
        self.assertFalse(self._reads(self.biller, others))
        self.assertTrue(self._reads(self.biller, own))
        for user in (self.reader, self.admin):
            self.assertTrue(self._reads(user, others))
            self.assertTrue(self._reads(user, own))

    def test_every_model_it_covers_is_read_without_error(self):
        self.safeguard._write_rules()
        acl_state.rules_now(self.env)
        covered = [
            name for name in [self.safeguard.model_name] + list(self.safeguard._entry()['also'])
            if name in self.env
        ]
        self.assertEqual(
            sorted(self.safeguard.rule_ids.mapped('model_id.model')), sorted(covered))
        for name in covered:
            self.env[name].with_user(self.biller).search_count([])

    # ── The daily work of whoever invoices ──────────────────────────────

    def _turn_on(self):
        self.safeguard._write_rules()
        acl_state.rules_now(self.env)

    def _forget(self):
        """Odoo checks who reads when it reads, not when it is in memory."""
        if hasattr(self.env, 'invalidate_all'):
            self.env.invalidate_all()
        else:
            self.env['base'].flush()
            self.env['base'].invalidate_cache()

    def _journal(self, kind):
        journal = self.env['account.journal'].search([
            ('type', '=', kind), ('company_id', '=', self.env.company.id),
        ], limit=1)
        if not journal or (kind != 'bank' and not journal.default_account_id):
            self.skipTest('This database has no chart of accounts.')
        return journal

    def _invoice(self, user, move_type, **line):
        kind = 'sale' if move_type.startswith('out') else 'purchase'
        journal = self._journal(kind)
        partner = self.env['res.partner'].sudo().create({'name': 'ACME Ejemplo SL'})
        return self.env['account.move'].with_user(user).create({
            'move_type': move_type,
            'journal_id': journal.id,
            'partner_id': partner.id,
            'invoice_date': '2026-01-15',
            'ref': 'ACME-%s' % partner.id,
            'invoice_line_ids': [(0, 0, dict({
                'name': 'ACME work', 'quantity': 1, 'price_unit': 100.0,
                'account_id': journal.default_account_id.id, 'tax_ids': [(6, 0, [])],
            }, **line))],
        })

    def _pay(self, user, invoice):
        self.env['account.payment.register'].with_user(user).with_context(
            active_model='account.move', active_ids=invoice.ids,
        ).create({'journal_id': self._journal('bank').id})._create_payments()

    def _opens(self, user, invoice):
        """What the invoice form reads, with nothing in memory."""
        self._forget()
        return invoice.with_user(user).read([
            'name', 'state', 'payment_state', 'amount_residual', 'line_ids',
            'invoice_line_ids', 'invoice_payments_widget',
            'invoice_outstanding_credits_debits_widget',
        ])[0]

    def test_invoices_posts_and_collects(self):
        self._turn_on()
        invoice = self._invoice(self.biller, 'out_invoice')
        invoice.action_post()
        self._pay(self.biller, invoice)
        self.assertIn(
            self._opens(self.biller, invoice)['payment_state'], ('paid', 'in_payment'))

    def test_opens_its_bill_that_accounting_paid(self):
        """Odoo 14 to 16 read the payment's items to paint the bill."""
        self._turn_on()
        bill = self._invoice(self.biller, 'in_invoice')
        bill.action_post()
        self._pay(self.reader, bill.with_user(self.reader))
        self.assertIn(
            self._opens(self.biller, bill)['payment_state'], ('paid', 'in_payment'))

    def test_opens_a_customer_invoice_of_another_already_paid(self):
        self._turn_on()
        invoice = self._invoice(self.reader, 'out_invoice')
        invoice.action_post()
        self._pay(self.reader, invoice)
        self.assertTrue(self._opens(self.biller, invoice)['name'])

    def test_opens_an_order_whose_bill_it_does_not_read(self):
        if 'purchase.order' not in self.env:
            self.skipTest('Purchase is not installed.')
        buyer = self._person(
            'buyer', 'account.group_account_invoice', 'purchase.group_purchase_user')
        product = self.env['product.product'].create({'name': 'ACME part'})
        order = self.env['purchase.order'].create({
            'partner_id': self.env['res.partner'].sudo().create({'name': 'ACME Ejemplo'}).id,
            'order_line': [(0, 0, {
                'name': 'ACME part', 'product_id': product.id,
                'product_qty': 1.0, 'price_unit': 100.0,
            })],
        })
        accountant = self._person(
            'accountant', 'account.group_account_invoice',
            'account.group_account_readonly', 'purchase.group_purchase_user')
        bill = self._invoice(
            accountant, 'in_invoice', product_id=product.id,
            purchase_line_id=order.order_line.id)
        self._turn_on()
        self._forget()
        self.assertFalse(self._reads(buyer, bill))
        read = order.with_user(buyer).read(['name', 'invoice_ids', 'invoice_status'])[0]
        self.assertNotIn(bill.id, read['invoice_ids'])


@tagged('post_install', '-at_install', 'pns_acl_manager')
class TestAclRestrictions(TransactionCase):
    """Safeguards and confidential lists travel without the profiles."""

    def setUp(self):
        super().setUp()
        suffix = self.env.cr.dbname
        Partner = self.env['res.partner'].sudo()
        self.acme = Partner.create({
            'name': 'ACME Inversiones Ejemplo SL', 'is_company': True, 'ref': 'ACL-RES-1',
        })
        self.other = Partner.create({
            'name': 'ACME Fondos Ejemplo SL', 'is_company': True, 'ref': 'ACL-RES-2',
        })
        self.on, self.off = [
            self.env['acl.safeguard'].create({
                'code': code,
                'title': code,
                'model_name': 'res.partner.category',
                'group_ref': 'base.group_user',
                'domain': "[('id', '=', 0)]",
            }) for code in ('acme_res_on', 'acme_res_off')
        ]
        self.group = self.env['res.groups'].create({'name': 'ACME sales %s' % suffix})
        self.source = self._map('ACME source', '9998', self.acme, self.on)
        self.target = self._map('ACME target', '9997', self.other, self.off)

    def _map(self, name, code, partner, safeguard):
        acl_map = self.env['acl.map'].create({
            'name': name,
            'safeguard_ids': [(6, 0, safeguard.ids)],
            'confidential_account_ids': [(0, 0, {'code': code, 'note': 'ACME why'})],
            'confidential_partner_ids': [(0, 0, {'partner_id': partner.id})],
        })
        self.env['acl.profile'].create({
            'map_id': acl_map.id, 'name': name, 'group_ids': [(6, 0, self.group.ids)],
        })
        acl_map._keep_original()
        return acl_map

    def _import(self, data, **values):
        action = self.env['acl.restrictions.wizard']._open(self.target)
        wizard = self.env['acl.restrictions.wizard'].browse(action['res_id'])
        wizard.write(dict(
            values, json_file=base64.b64encode(json.dumps(data).encode('utf-8')).decode(),
        ))
        wizard.action_import()
        return wizard

    def _codes(self):
        return sorted(self.target.confidential_account_ids.mapped('code'))

    def test_the_file_has_restrictions_only(self):
        data = map_io.export_restrictions(self.source)
        self.assertEqual(
            set(data),
            {'what', 'map', 'safeguards', 'confidential_accounts', 'confidential_partners'},
        )
        with self.assertRaises(UserError):
            map_io.import_file(self.env, data)

    def test_they_are_added_and_the_profiles_stay(self):
        profiles = self.target.profile_ids
        wizard = self._import(map_io.export_restrictions(self.source))
        self.assertEqual(self._codes(), ['9997', '9998'])
        self.assertEqual(
            self.target.confidential_partner_ids.mapped('partner_id'), self.acme | self.other)
        self.assertEqual(
            self.target.safeguard_ids, self.on | self.off,
            'One that is off in the file is not turned off here.')
        self.assertEqual(self.target.profile_ids, profiles)
        self.assertEqual(profiles.group_ids, self.group)
        self.assertIn('9998', wizard.result_html)
        self.assertNotIn('9997', wizard.result_text)
        # Again: nothing twice.
        self._import(map_io.export_restrictions(self.source))
        self.assertEqual(self._codes(), ['9997', '9998'])
        # As any edit: the map goes back.
        self.target._discard_changes()
        self.assertEqual(self._codes(), ['9997'])
        self.assertEqual(self.target.safeguard_ids, self.off)

    def test_replace_leaves_those_of_the_file(self):
        wizard = self._import(map_io.export_restrictions(self.source), replace=True)
        self.assertEqual(self._codes(), ['9998'])
        self.assertEqual(self.target.confidential_partner_ids.partner_id, self.acme)
        self.assertEqual(self.target.safeguard_ids, self.on)
        self.assertIn('9997', wizard.result_text, 'What goes is said.')

    def test_a_list_the_file_lacks_is_left_alone(self):
        data = map_io.export_restrictions(self.source)
        del data['confidential_accounts'], data['safeguards']
        self._import(data, replace=True)
        self.assertEqual(self._codes(), ['9997'])
        self.assertEqual(self.target.safeguard_ids, self.off)
        self.assertEqual(self.target.confidential_partner_ids.partner_id, self.acme)

    def test_a_whole_map_gives_its_restrictions(self):
        self._import(map_io.export_map(self.source))
        self.assertEqual(self._codes(), ['9997', '9998'])
        self.assertEqual(self.target.profile_ids.mapped('name'), ['ACME target'])

    def test_a_file_without_restrictions_is_refused(self):
        for data in ({'what': 'acl.map', 'profiles': []}, {'what': 'ai.skill'}, []):
            with self.assertRaises(UserError):
                self._import(data)

    def test_on_the_map_in_force_they_wait(self):
        self.target._put_in_force()
        held = self.env['acl.confidential.account']._held_codes()
        self._import(map_io.export_restrictions(self.source))
        self.assertEqual(self.env['acl.confidential.account']._held_codes(), held)
        self.assertFalse(self.on.enabled)
        self.assertIn('9998', self.target._confidential_changes()[0])
