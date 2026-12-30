# -*- coding: utf-8 -*-
# SPDX-License-Identifier: Apache-2.0
# Copyright (C) 2026 Patanegra Soft <https://patanegra.com>
"""Install/update hooks: seed ACL knowledge and pin suite agents."""

import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

MODULE_NAME = 'pns_acl_manager'
ICP_KNOWLEDGE_STAMP = 'pns_acl_manager.knowledge_stamp'
ICP_SAFEGUARDS_ON_MAP = 'pns_acl_manager.safeguards_on_map'
_SUITE_AGENT_CODES = ('pns_ai_mcp', 'pns_ai_chatboo')
_PACK_TOKEN = '@pns_acl_manager'


def _env_from_hook_args(args):
    from odoo.release import version_info

    if version_info[0] >= 17:
        return args[0]
    cr, _registry = args
    return api.Environment(cr, SUPERUSER_ID, {})


def _pin_helpers():
    try:
        from odoo.addons.pns_ai_mcp.utils.agent_identity import (
            drop_pin_tokens,
            ensure_pin_token,
        )
        return drop_pin_tokens, ensure_pin_token
    except ImportError:
        def _ensure(raw, token):
            tokens = []
            seen = set()
            for part in (raw or '').replace(',', '\n').replace(';', '\n').split('\n'):
                item = part.strip()
                if item and item not in seen:
                    seen.add(item)
                    tokens.append(item)
            if token and token not in seen:
                tokens.append(token)
            return '\n'.join(tokens)

        def _drop(raw, drops):
            drop = set(drops or ())
            tokens = []
            seen = set()
            for part in (raw or '').replace(',', '\n').replace(';', '\n').split('\n'):
                item = part.strip()
                if item and item not in seen and item not in drop:
                    seen.add(item)
                    tokens.append(item)
            return '\n'.join(tokens)

        return _drop, _ensure


def pin_pack_on_suite_agents(env):
    """Write ``@pns_acl_manager`` on MCP/Chatboo; drop leftover ``acl_security``."""
    if 'ai.agent' not in env:
        return
    drop_pin_tokens, ensure_pin_token = _pin_helpers()
    Agent = env['ai.agent'].sudo()
    for code in _SUITE_AGENT_CODES:
        agent = Agent.search([('code', '=', code)], limit=1)
        if not agent:
            continue
        current = agent.default_context_codes or ''
        updated = drop_pin_tokens(current, ('acl_security',))
        updated = ensure_pin_token(updated, _PACK_TOKEN)
        if updated != current:
            agent.write({'default_context_codes': updated})


def unpin_pack_from_suite_agents(env):
    if 'ai.agent' not in env:
        return
    drop_pin_tokens, _ensure = _pin_helpers()
    Agent = env['ai.agent'].sudo()
    for code in _SUITE_AGENT_CODES:
        agent = Agent.search([('code', '=', code)], limit=1)
        if not agent:
            continue
        current = agent.default_context_codes or ''
        updated = drop_pin_tokens(current, (_PACK_TOKEN, 'acl_security'))
        if updated != current:
            agent.write({'default_context_codes': updated})


def _module_version(env):
    Module = env['ir.module.module'].sudo()
    row = Module.search([('name', '=', MODULE_NAME)], limit=1)
    if not row:
        return ''
    return (row.latest_version or row.installed_version or '').strip()


def _write_knowledge_stamp(env):
    if 'ir.config_parameter' not in env:
        return
    env['ir.config_parameter'].sudo().set_param(
        ICP_KNOWLEDGE_STAMP, _module_version(env),
    )


def offer_knowledge_to_mcp(env, reason='manual'):
    """Import this module's contexts and pin suite agents."""
    if 'ai.context' not in env:
        _resync_selectors(env)
        _resync_safeguards(env)
        _keep_missing_originals(env)
        return None
    try:
        report = env['ai.context'].with_context(
            skip_hardcoded_restrictions=True,
        )._import_all_from_module(
            replace_existing=True,
            module_name=MODULE_NAME,
        )
        pin_pack_on_suite_agents(env)
        _write_knowledge_stamp(env)
        _logger.info('ACL Manager: offered contexts (%s): %s', reason, report)
    except Exception:
        _logger.warning(
            'ACL Manager: offer knowledge failed (%s)', reason, exc_info=True,
        )
        report = None
    _resync_selectors(env)
    _resync_safeguards(env)
    _keep_missing_originals(env)
    return report


def maybe_offer_knowledge(env, reason='registry'):
    """Re-offer when version changed; always re-pin (survives AI reinstall)."""
    if 'ai.context' not in env or 'ir.config_parameter' not in env:
        return False
    stamp = _module_version(env)
    prev = (
        env['ir.config_parameter'].sudo().get_param(ICP_KNOWLEDGE_STAMP, '')
        or ''
    ).strip()
    if prev == stamp and stamp:
        pin_pack_on_suite_agents(env)
        return False
    offer_knowledge_to_mcp(env, reason=reason)
    return True


def post_init_hook(*args):
    """Odoo 14: (cr, registry). Odoo 17+: (env,)."""
    env = _env_from_hook_args(args)
    offer_knowledge_to_mcp(env, reason='post_init')


def uninstall_hook(*args):
    """Drop ACL-owned factory knowledge and the runtime pin.

    Signature: Odoo 14 ``(cr, registry)`` · Odoo 17+ ``(env,)``.
    """
    env = _env_from_hook_args(args)
    try:
        # Safeguard rules have no external id: Odoo would leave them behind.
        if 'acl.safeguard' in env:
            env['acl.safeguard'].sudo().search([]).mapped('rule_ids').unlink()
        if 'acl.confidential.account' in env:
            env['acl.confidential.account'].sudo()._drop_rules()
        if 'acl.confidential.partner' in env:
            env['acl.confidential.partner'].sudo()._drop_rules()
        from .utils import company_rules
        company_rules.rules(env).unlink()
    except Exception:
        _logger.warning('ACL Manager: safeguard rules not removed', exc_info=True)
    try:
        unpin_pack_from_suite_agents(env)
    except Exception:
        _logger.warning('ACL Manager: unpin failed', exc_info=True)
    try:
        from odoo.addons.pns_ai_mcp.hooks import (
            uninstall_factory_knowledge_for_module,
        )
        uninstall_factory_knowledge_for_module(env, MODULE_NAME)
    except Exception:
        _logger.warning(
            'ACL Manager: uninstall factory knowledge failed', exc_info=True,
        )


def _resync_safeguards(env):
    """One row per safeguard of the catalog; rules of those turned on
    written again after an update."""
    if 'acl.safeguard' not in env:
        return
    try:
        env['acl.safeguard'].sudo()._sync_catalog()
        _safeguards_onto_map_in_force(env)
    except Exception:
        _logger.warning('ACL Manager: safeguard resync failed', exc_info=True)
    if 'acl.confidential.account' not in env:
        return
    try:
        env['acl.confidential.account'].sudo()._resync()
        env['acl.confidential.partner'].sudo()._resync()
    except Exception:
        _logger.warning('ACL Manager: confidential accounts resync failed', exc_info=True)


def _safeguards_onto_map_in_force(env):
    """Once: safeguards turned on before maps carried them go onto the map
    in force, so that putting it in force again turns none off."""
    params = env['ir.config_parameter'].sudo()
    if params.get_param(ICP_SAFEGUARDS_ON_MAP):
        return
    in_force = env['acl.map'].sudo().search([('in_force', '=', True)], limit=1)
    on = env['acl.safeguard'].sudo().search([('enabled', '=', True)])
    if in_force and on:
        in_force.safeguard_ids = [(4, safeguard.id) for safeguard in on]
    params.set_param(ICP_SAFEGUARDS_ON_MAP, '1')


def _keep_missing_originals(env):
    """Maps from before 3.0.70 get their original."""
    if 'acl.map' not in env:
        return
    try:
        with env.cr.savepoint():
            env['acl.map'].sudo()._keep_missing_originals()
    except Exception:
        _logger.warning('ACL Manager: originals of the maps not kept', exc_info=True)


def _resync_selectors(env):
    """Rebuild each selector's group, access row and rule after an update."""
    if 'acl.selector' not in env:
        return
    try:
        selectors = env['acl.selector'].sudo().with_context(
            active_test=False,
        ).search([])
        if selectors:
            selectors._sync_pieces()
            _logger.info('ACL Manager: resynced %s selector(s)', len(selectors))
    except Exception:
        _logger.warning('ACL Manager: selector resync failed', exc_info=True)
