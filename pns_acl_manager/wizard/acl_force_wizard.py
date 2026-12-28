# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Put a map in force, in two steps. Nothing reaches Odoo before the last
button.

1. Made by hand: what changed in Odoo since the last put in force and the
   map does not agree with, and groups people hold that the map does not
   give (outside the map: kept as extra groups or taken away). The code fixes the options of each case and
   proposes one that keeps what Odoo holds; the agent may write the question
   in the user's language and pick another allowed option. Answers that keep
   something change the map.
2. Who gains and loses what (groups and companies), person by person, and what the confidential
   lists hide, model by model (counted in the background). Then the history
   copy, the write, and the pointer.
"""

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.pns_base.utils.compat import USER_GROUPS_FIELD

from ..utils import acl_state, clustering, company_rules

# Share of profile mates holding a group above which adding it to the
# profile is proposed instead of an extra group.
PROFILE_SHARE = 0.5


class AclForceWizard(models.TransientModel):
    _name = 'acl.force.wizard'
    _description = 'Put a map in force'

    map_id = fields.Many2one(
        'acl.map', string='Permission map', required=True, readonly=True,
        ondelete='cascade',
    )
    previous_id = fields.Many2one(
        'acl.map', string='In force now', readonly=True, ondelete='set null',
    )
    applying = fields.Boolean(related='map_id.in_force', string='Map in force')
    step = fields.Selection(
        [('hand', 'Made by hand'), ('plan', 'Who gains and loses what')],
        string='Step',
        default='hand',
        readonly=True,
    )
    case_ids = fields.One2many('acl.force.case', 'wizard_id', string='Cases')
    line_ids = fields.One2many('acl.force.line', 'wizard_id', string='Users')
    case_count = fields.Integer(string='Cases', readonly=True)
    user_count = fields.Integer(string='Users who change', readonly=True)
    safeguard_on_ids = fields.Many2many(
        'acl.safeguard', 'acl_force_wizard_safeguard_on_rel', 'wizard_id',
        'safeguard_id', string='Safeguards turned on', readonly=True,
    )
    safeguard_off_ids = fields.Many2many(
        'acl.safeguard', 'acl_force_wizard_safeguard_off_rel', 'wizard_id',
        'safeguard_id', string='Safeguards turned off', readonly=True,
    )
    safeguard_on_count = fields.Integer(string='Safeguards to turn on', readonly=True)
    safeguard_off_count = fields.Integer(string='Safeguards to turn off', readonly=True)
    confidential_added = fields.Char(
        string='Confidential accounts added', readonly=True,
        help='Codes whose rules putting in force writes.',
    )
    confidential_removed = fields.Char(
        string='Confidential accounts taken away', readonly=True,
        help='Codes whose rules putting in force takes away.',
    )
    confidential_partners_added = fields.Char(
        string='Confidential contacts added', readonly=True,
        help='Contacts whose rules putting in force writes.',
    )
    confidential_partners_removed = fields.Char(
        string='Confidential contacts taken away', readonly=True,
        help='Contacts whose rules putting in force takes away.',
    )
    hidden_ids = fields.One2many(
        'acl.force.hidden', 'wizard_id', string='What it hides',
        help='Model by model, the rows whoever lacks See confidential '
             'information would not read. Look for configuration (taxes, '
             'fiscal positions, stock locations): Odoo computes with the rows '
             'the person reads.',
    )
    hidden_count = fields.Integer(string='Models with rows hidden', readonly=True)
    company_rule_count = fields.Integer(
        string='Models narrowed by company', readonly=True,
        help='People in one profile per company: on these models each profile '
             'reaches only its companies (and the rows without a company).',
    )
    agent_note = fields.Char(string='Agent', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        wizards = super().create(vals_list)
        for wizard in wizards:
            wizard.previous_id = self.env['acl.map'].search(
                [('in_force', '=', True)], limit=1,
            )
            wizard._fill_cases()
            if not wizard.case_ids:
                wizard._fill_plan()
        return wizards

    def _reopen(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Put in force'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
        }

    # ── Step 1: made by hand ────────────────────────────────────────────

    def _fill_cases(self):
        self.ensure_one()
        Map = self.env['acl.map']
        Users = self.env['res.users']
        target = self.map_id
        previous = self.previous_id
        applied = previous._applied() if previous else {}
        managed = target._managed_group_ids()
        if previous:
            managed |= previous._managed_before()
        wanted = target._wanted()
        # A person in several profiles (one per company): their first one
        # answers for them; a group lost is looked for in all of them.
        members = {}
        for member in target.member_ids:
            members.setdefault(member.user_id.id, member)
        held_cache = {}

        def held_of(user):
            if user.id not in held_cache:
                held_cache[user.id] = Map._held(user)
            return held_cache[user.id]

        cases = []
        outside = target._outside(managed)
        for gid in sorted(outside):
            cases.append(self._outside_case(gid, outside[gid], members))
        for user in Map._users_to_manage():
            held = held_of(user)
            member = members.get(user.id)
            if not member:
                if held & managed:
                    cases.append(self._not_in_map(user, held))
                continue
            base = applied.get(user.id)
            if base is None:
                continue
            want = wanted.get(user.id, set())
            mates = member.profile_id.member_ids.mapped('user_id') - user
            # Groups the map does not manage are the outside cases above.
            gained = ((held - base) - want) & managed
            for gid in sorted(Users._acl_groups_choices(gained)):
                holders = len([
                    mate for mate in mates
                    if mate.active and gid in held_of(mate)
                ])
                cases.append(self._gained(member, gid, holders, len(mates)))
            for gid in sorted(Users._acl_groups_choices((base - held) & want)):
                mine = target.member_ids.filtered(lambda m, uid=user.id: m.user_id.id == uid)
                cases.append(self._lost(
                    mine.filtered(lambda m, gid=gid: gid in m.extra_group_ids.ids)[:1] or member,
                    gid,
                ))
        for member in target.member_ids.filtered(lambda m: not m.user_id.active):
            cases.append(self._archived(member))
        Case = self.env['acl.force.case']
        for sequence, (vals, options, default) in enumerate(cases, start=1):
            vals.update({
                'wizard_id': self.id,
                'sequence': sequence,
                'option_ids': [(0, 0, option) for option in options],
            })
            case = Case.create(vals)
            # No default for a group outside the map: keeping it by a click
            # through is how a hidden group stays.
            if default:
                case.choice_id = case.option_ids.filtered(
                    lambda o, key=default: o.key == key
                )[:1]
        self.case_count = len(cases)

    def _outside_case(self, gid, user_ids, members):
        Users = self.env['res.users'].sudo()
        group = self.env['res.groups'].browse(gid)
        people = Users.browse(sorted(user_ids))
        names = ', '.join(people.mapped('name'))
        return {
            'kind': 'outside',
            'user_ids': [(6, 0, people.ids)],
            'group_id': gid,
            'question': _('"%(group)s" is held by %(people)s, and no profile '
                          'or extra group of the map gives it. What should '
                          'the map do?') % {
                'group': group.display_name, 'people': names,
            },
            'reason': _('Nothing is marked: pick one. Kept, it becomes an extra '
                        'group and shows on their cards; taken away, they lose '
                        'it and what comes only with it.'),
        }, [
            {'key': 'add_extra', 'label': _(
                'Keep it: add it to the extra groups of these people')},
            {'key': 'remove', 'label': _('Take it away from these people')},
        ], None

    def _gained(self, member, gid, holders, mates):
        user = member.user_id
        group = self.env['res.groups'].browse(gid)
        profile = member.profile_id
        options = [
            {'key': 'add_extra', 'label': _(
                'Keep it: add it to the extra groups of %s') % user.name},
            {'key': 'add_profile', 'label': _(
                'Keep it: add it to profile %s (everybody in it gets it)'
            ) % profile.name},
            {'key': 'remove', 'label': _('Take it away from %s') % user.name},
        ]
        if mates >= 2 and holders / mates >= PROFILE_SHARE:
            default = 'add_profile'
            reason = _('%(holders)s of %(mates)s other people in %(profile)s '
                       'also have it.') % {
                'holders': holders, 'mates': mates, 'profile': profile.name,
            }
        else:
            default = 'add_extra'
            reason = _('An extra group keeps what Odoo holds and changes nobody '
                       'else.')
        return {
            'kind': 'gained',
            'user_id': user.id,
            'group_id': gid,
            'member_id': member.id,
            'profile_id': profile.id,
            'question': _('%(user)s has "%(group)s" in Odoo, and the map does '
                          'not give it. What should the map do?') % {
                'user': user.name, 'group': group.display_name,
            },
            'reason': reason,
        }, options, default

    def _lost(self, member, gid):
        user = member.user_id
        group = self.env['res.groups'].browse(gid)
        options = [{'key': 'restore', 'label': _(
            'Give it back: the map says so')}]
        if gid in member.extra_group_ids.ids:
            options.append({'key': 'keep_loss', 'label': _(
                'Accept the loss: take it out of the extra groups of %s'
            ) % user.name})
            default = 'keep_loss'
            reason = _('It came from the extra groups of this person: accepting '
                       'the loss keeps what Odoo holds.')
        else:
            default = 'restore'
            reason = _('It comes with the profile: only the whole profile could '
                       'lose it.')
        return {
            'kind': 'lost',
            'user_id': user.id,
            'group_id': gid,
            'member_id': member.id,
            'profile_id': member.profile_id.id,
            'question': _('%(user)s no longer has "%(group)s" in Odoo, and the '
                          'map gives it. What should the map do?') % {
                'user': user.name, 'group': group.display_name,
            },
            'reason': reason,
        }, options, default

    def _not_in_map(self, user, held):
        Map = self.env['acl.map']
        Users = self.env['res.users']
        floor = Map._floor_group_ids()
        profiles = self.map_id.profile_ids
        candidates = {
            profile.id: Users._acl_groups_closure(profile.group_ids.ids) - floor
            for profile in profiles
        }
        best = clustering.closest(held, candidates)
        options = [
            {
                'key': 'profile_%s' % profile.id,
                'label': _('Put them in profile %s (the rest stays as extra '
                           'groups)') % profile.name,
                'profile_id': profile.id,
            }
            for profile in profiles
        ]
        options.append({'key': 'none', 'label': _(
            'Leave them without a profile: they lose what the map manages')})
        if best:
            default = 'profile_%s' % best
            reason = _('Closest profile: %s. What they hold beyond it stays as '
                       'extra groups.') % profiles.browse(best).name
        else:
            default = 'none'
            reason = _('The map has no profile yet.')
        return {
            'kind': 'not_in_map',
            'user_id': user.id,
            'profile_id': best or False,
            'question': _('%s holds groups the map manages but is in no profile '
                          'of the map. Where should they go?') % user.name,
            'reason': reason,
        }, options, default

    def _archived(self, member):
        user = member.user_id
        return {
            'kind': 'archived',
            'user_id': user.id,
            'member_id': member.id,
            'profile_id': member.profile_id.id,
            'question': _('%s is archived and still in the map.') % user.name,
            'reason': _('Archived users are not changed; taking them out keeps '
                        'the map tidy.'),
        }, [
            {'key': 'drop', 'label': _('Take them out of the map')},
            {'key': 'keep', 'label': _('Leave them in the map')},
        ], 'drop'

    def action_ask_agent(self):
        """Ask the ACL Manager agent to word each case and pick an option."""
        self.ensure_one()
        try:
            answered = self.env['acl.case.advisor']._advise(self.case_ids)
            self.agent_note = _('The agent answered %(n)s of %(total)s cases.') % {
                'n': answered, 'total': len(self.case_ids),
            }
        except UserError as exc:
            self.agent_note = _('The agent did not answer: %s') % exc.args[0]
        except Exception as exc:  # noqa: BLE001 - the proposals stay as they are
            self.agent_note = _('The agent did not answer: %s') % exc
        return self._reopen()

    def _apply_answers(self):
        """Change the map as the answers say. Nothing reaches Odoo yet."""
        self.ensure_one()
        if self.case_ids.filtered(lambda c: not c.choice_id):
            raise UserError(_('Every case needs an answer.'))
        Row = self.env['acl.profile.group']
        Member = self.env['acl.profile.member']
        Map = self.env['acl.map']
        for case in self.case_ids:
            key = case.choice_id.key
            member = case.member_id
            if case.kind == 'gained' and member:
                if key == 'add_extra':
                    member.extra_group_ids = [(4, case.group_id.id)]
                elif key == 'add_profile':
                    Row.create({
                        'profile_id': member.profile_id.id,
                        'group_id': case.group_id.id,
                    })
            elif case.kind == 'outside' and key == 'add_extra':
                for user in case.user_ids:
                    found = self.map_id.member_ids.filtered(
                        lambda m, user=user: m.user_id == user
                    )
                    found.extra_group_ids = [(4, case.group_id.id)]
            elif case.kind == 'lost' and member and key == 'keep_loss':
                member.extra_group_ids = [(3, case.group_id.id)]
            elif case.kind == 'not_in_map' and case.choice_id.profile_id:
                profile = case.choice_id.profile_id
                picks = case.user_id.sudo()[USER_GROUPS_FIELD].ids
                Member.create({
                    'profile_id': profile.id,
                    'user_id': case.user_id.id,
                    'extra_group_ids': [(6, 0, sorted(Map._own_extras(
                        picks, profile.group_ids.ids,
                    )))],
                })
            elif case.kind == 'archived' and member and key == 'drop':
                member.unlink()
        acl_state.forget(self.env)

    def _force_remove(self):
        """``{user_id: set(group ids)}`` taken away by the answers: the group
        and what it implies (Odoo brings back what a kept group implies)."""
        Users = self.env['res.users']
        floor = self.env['acl.map']._floor_group_ids()
        out = {}
        for case in self.case_ids:
            if case.choice_id.key != 'remove' or case.kind not in ('gained', 'outside'):
                continue
            gone = Users._acl_groups_closure([case.group_id.id]) - floor
            for user in (case.user_ids if case.kind == 'outside' else case.user_id):
                out.setdefault(user.id, set()).update(gone)
        return out

    def action_next(self):
        self.ensure_one()
        self._apply_answers()
        self._fill_plan()
        return self._show_plan()

    # ── Step 2: who gains and loses what ────────────────────────────────

    def _fill_plan(self):
        self.ensure_one()
        Users = self.env['res.users']
        previous = self.previous_id
        managed_before = previous._managed_before() if previous else set()
        plan = self.map_id._planned_groups(managed_before, self._force_remove())
        people = {}
        for user, current, new_ids in plan:
            before = Users._acl_groups_closure(current)
            after = Users._acl_groups_closure(new_ids)
            people[user.id] = {
                'user_id': user.id,
                'added_group_ids': [(6, 0, sorted(
                    Users._acl_groups_choices(after - before),
                ))],
                'removed_group_ids': [(6, 0, sorted(
                    Users._acl_groups_choices(before - after),
                ))],
            }
        for user, current, want in self.map_id._planned_companies():
            people.setdefault(user.id, {'user_id': user.id}).update({
                'added_company_ids': [(6, 0, sorted(want - current))],
                'removed_company_ids': [(6, 0, sorted(current - want))],
            })
        lines = [(5, 0, 0)] + [(0, 0, vals) for vals in people.values()]
        turned_on, turned_off = self.map_id._safeguard_changes()
        codes_added, codes_removed = self.map_id._confidential_changes()
        partners_added, partners_removed = self.map_id._confidential_partner_changes()
        self.write({
            'step': 'plan',
            'line_ids': lines,
            'user_count': len(people),
            'safeguard_on_ids': [(6, 0, turned_on.ids)],
            'safeguard_off_ids': [(6, 0, turned_off.ids)],
            'safeguard_on_count': len(turned_on),
            'safeguard_off_count': len(turned_off),
            'confidential_added': ', '.join(codes_added) or False,
            'confidential_removed': ', '.join(codes_removed) or False,
            'confidential_partners_added': ', '.join(partners_added.mapped('display_name')) or False,
            'confidential_partners_removed': ', '.join(partners_removed.mapped('display_name')) or False,
            'company_rule_count': len({
                model for model, _perms, _domain in company_rules.wanted(
                    self.env, self.map_id._wanted_split(),
                    self.env['acl.map']._floor_group_ids(),
                ).values()
            }),
        })

    def _show_plan(self):
        """The plan; first, in the background, what the confidential lists
        hide (it reads every model that points at an account or a
        contact). The progress dialog comes back to this wizard."""
        self.ensure_one()
        if self.step != 'plan' or not self.map_id._lists_confidential():
            return self._reopen()
        return self.env['pns.progress.job']._launch(
            _('Count what it hides: %s') % self.map_id.name,
            self._name, '_count_job',
            args=[self.id],
            key='pns_acl_manager.force.count.%s' % self.id,
            done_action='pns_acl_manager.action_acl_force_reopen',
            done_label=_('Back to put in force'),
        )

    @api.model
    def _count_job(self, job, wizard_id):
        """Worker of ``pns.progress.job``: what the map's confidential lists
        hide, kept on the wizard for the plan."""
        wizard = self.browse(wizard_id).exists()
        if not wizard:
            raise UserError(_('Putting in force was closed. Start again.'))
        rows = wizard.map_id._hidden_rows(job)
        wizard.write({
            'hidden_ids': [(5, 0, 0)] + [(0, 0, row) for row in rows],
            'hidden_count': len(rows),
        })
        return wizard.map_id._hidden_summary(rows, _(
            'Counted what the confidential lists hide. Go back to put in '
            'force to see it with who gains and loses what.'
        ))

    @api.model
    def _reopen_last(self):
        """The caller's latest put in force again (where the progress dialog
        goes back to)."""
        wizard = self.search([('create_uid', '=', self.env.uid)], order='id desc', limit=1)
        if not wizard:
            return {'type': 'ir.actions.act_window_close'}
        return wizard._reopen()

    def action_confirm(self):
        """Copy Odoo to the history, then write it all at once."""
        self.ensure_one()
        if self.step != 'plan':
            raise UserError(_('Answer the cases made by hand first.'))
        self.map_id._check_admin()
        force_remove = {uid: sorted(gids) for uid, gids in self._force_remove().items()}
        return self.env['pns.progress.job']._launch(
            _('Put in force: %s') % self.map_id.name,
            'acl.map', '_put_in_force_job',
            args=[self.map_id.id, force_remove],
            key='pns_acl_manager.put_in_force',
            done_action='pns_acl_manager.action_acl_map',
            done_label=_('Open the maps'),
        )


class AclForceCase(models.TransientModel):
    _name = 'acl.force.case'
    _description = 'Put a map in force: a change made by hand'
    _order = 'sequence, id'

    wizard_id = fields.Many2one(
        'acl.force.wizard', required=True, ondelete='cascade',
    )
    sequence = fields.Integer(string='Sequence')
    kind = fields.Selection(
        [
            ('gained', 'Gained by hand'),
            ('lost', 'Lost by hand'),
            ('outside', 'Outside the map'),
            ('not_in_map', 'Not in the map'),
            ('archived', 'Archived user'),
        ],
        string='Case',
        readonly=True,
    )
    user_id = fields.Many2one('res.users', string='User', readonly=True)
    user_ids = fields.Many2many(
        'res.users', 'acl_force_case_user_rel', 'case_id', 'user_id',
        string='Users', readonly=True,
    )
    group_id = fields.Many2one('res.groups', string='Group', readonly=True)
    member_id = fields.Many2one(
        'acl.profile.member', string='Member', readonly=True,
        ondelete='set null',
    )
    profile_id = fields.Many2one(
        'acl.profile', string='Profile', readonly=True, ondelete='set null',
    )
    option_ids = fields.One2many(
        'acl.force.option', 'case_id', string='Options', readonly=True,
    )
    choice_id = fields.Many2one(
        'acl.force.option', string='Answer',
        domain="[('case_id', '=', id)]",
    )
    question = fields.Text(string='Question', readonly=True)
    reason = fields.Text(string='Why', readonly=True)
    proposed_by = fields.Selection(
        [('rule', 'ACL Manager'), ('ai', 'AI')],
        string='Proposed by',
        default='rule',
        readonly=True,
    )


class AclForceOption(models.TransientModel):
    _name = 'acl.force.option'
    _description = 'Put a map in force: one answer a case allows'
    _rec_name = 'label'
    _order = 'id'

    case_id = fields.Many2one(
        'acl.force.case', required=True, ondelete='cascade',
    )
    key = fields.Char(string='Key', required=True)
    label = fields.Char(string='Answer', required=True)
    profile_id = fields.Many2one(
        'acl.profile', string='Profile', ondelete='cascade',
    )


class AclForceLine(models.TransientModel):
    _name = 'acl.force.line'
    _description = 'Put a map in force: one person'
    _order = 'user_id'

    wizard_id = fields.Many2one(
        'acl.force.wizard', required=True, ondelete='cascade',
    )
    user_id = fields.Many2one('res.users', string='User', readonly=True)
    added_group_ids = fields.Many2many(
        'res.groups',
        'acl_force_line_added_rel',
        'line_id',
        'group_id',
        string='Groups gained',
        readonly=True,
    )
    removed_group_ids = fields.Many2many(
        'res.groups',
        'acl_force_line_removed_rel',
        'line_id',
        'group_id',
        string='Groups lost',
        readonly=True,
    )
    added_company_ids = fields.Many2many(
        'res.company',
        'acl_force_line_added_company_rel',
        'line_id',
        'company_id',
        string='Companies gained',
        readonly=True,
    )
    removed_company_ids = fields.Many2many(
        'res.company',
        'acl_force_line_removed_company_rel',
        'line_id',
        'company_id',
        string='Companies lost',
        readonly=True,
    )


class AclForceHidden(models.TransientModel):
    _name = 'acl.force.hidden'
    _description = 'Put a map in force: rows a confidential list hides'
    _order = 'kind, count desc, id'

    wizard_id = fields.Many2one(
        'acl.force.wizard', required=True, ondelete='cascade',
    )
    kind = fields.Selection(
        [('account', 'Confidential accounts'), ('partner', 'Confidential contacts')],
        string='List', readonly=True,
    )
    model = fields.Char(string='Technical name', readonly=True)
    name = fields.Char(string='Model', readonly=True)
    count = fields.Integer(string='Rows hidden', readonly=True)
