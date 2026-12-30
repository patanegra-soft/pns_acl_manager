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
from odoo.addons.pns_acl_manager.utils import map_io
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
        from odoo.addons.pns_acl_manager.utils import acl_state, map_io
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
