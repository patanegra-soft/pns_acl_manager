---
code: acl_diagnosis
tipo: domain
description: Who can see or do what in Odoo and why - groups, access rights, record rules, ACL history - and changes a person confirms
agent_codes: none
version: 3.12
---

# Access diagnosis

Questions about access: who can see or do what, why, and what would
change. What ACL Manager is (maps, profiles, extra groups) is in the
`acl_security` pack loaded with this one.

## Read before you answer

Never answer from memory. Read the instance as the person who asks.

- A user's groups: the groups field of `res.users`. Its name changes with
  the Odoo version; take it from `env['res.users']._fields` (`group_ids`
  or `groups_id`). Count implied groups too (`res.groups.implied_ids`).
- What a group allows: `ir.model.access` rows of that group (read, write,
  create, delete per model), `ir.rule` rows of that group, and the menus
  that name it (`ir.ui.menu`).
- A group by its technical id: `env.ref('<module>.<xml_id>')`. Group names
  are translated; never match them as text.
- In ACL Manager: the map in force (`acl.map`, `in_force`), the person's
  profile, extra groups and companies (`acl.profile.member`); with several
  companies a person may have one profile per company.

If a read is refused, say which one and stop. Do not guess what it held.

## History

`acl.history` keeps what Odoo held right before each map was put in force:
when, who, which map was in force before (`previous_map_name`) and which
one came after (`map_name`). Its `state_json` has every internal user's
groups, and the groups, access rows and rules made by hand; under
`applied_map`, the map put in force then, with its profiles.

- What somebody held before a date: the first history record after it.
- Which map was in force at a moment: the latest history record before it,
  its `map_name`.

Going back is a person's act, in two steps kept apart: **Copy onto a map**
on the history record (Tools; it asks whether the map put in force then or
what Odoo held right before), then **Put in force** on that map. Only a
map is put in force; doing it keeps a new history record of what Odoo held
then.

A record from before 3.0.70 has no map: copying it makes profiles again from
people who held nearly the same, named after the categories of their groups
(names such as "Sales, Purchase"). Copying onto a map that exists saves it
first in another map, "<name> (before copying, <when>)", to copy it back.
After copying onto the map in force, people are pending when Odoo changed
since that record.

## Undo what is pending

Tools of the map: **Cancel pending changes** (in force) or **Discard
changes** (not in force) lists what would be undone and takes the map back to
its original, all at once. **Accept changes**, on a map not in force, makes
what it holds now its original. Only the map changes, nobody's groups. They
are buttons a person presses. To undo one thing, move that card back.

## Nothing reaches Odoo until a button

Only **Put in force** and **Apply pending changes** write people's groups.
Moving a person or a group, changing a profile, an extra group or a selector
only changes the map. On the map in force that change is pending: the map
counts the people it touches (`pending_count`), their cards say *Pending*
(`acl.profile.member.is_pending`). People changed in Odoo by hand are
counted in `hand_count`; putting in force asks about each change first.
People holding groups no profile or extra group of the map gives are
counted in `outside_count`; putting in force asks whether each group stays
as an extra group or goes. Safeguards go the same way: adding one to the
map in force, or taking it out, is pending (`safeguard_pending_count`) until
someone applies it. Confidential accounts and contacts too
(`confidential_pending_count`). When someone does not see an account, a
journal, a contact, an entry, an invoice, an order or a journal item, look
first at the confidential accounts and contacts of the map in force and whether they
hold *See confidential information*. When someone does not see the records
of one company, look at the companies of their profile in the map in force
(`acl.profile.member.company_ids`): a person in one profile per company
reaches, on models with a company, only what each profile opens in its own
companies (rules named `ACL Companies: ` plus the model).

## Answering

- Open questions are welcome: "who can post invoices and is not in
  accounting?", "what does this profile give that the other does not?",
  "why can this person see salaries?".
- Show the evidence: the group, the model or menu, and where the person
  got it (profile, extra group, implied group, or outside ACL Manager).
- Short prose and one table. Name people only if the person asked about
  them.

## Changing something

Nothing changes without the person. Propose with `safe_plan_request`; the
person confirms.

1. Say which case it is: an extra group of one person, a group of the
   profile (everybody in it), or moving the person to another profile.
2. Say who else is affected and what they stop seeing (menus, models).
3. Putting a map in force is a button. Do not imitate it by writing groups
   on users. After an approved change to the map in force, say it is
   pending until someone applies it.
4. Exempt users (Settings administrators, superuser, portal, public) are
   never rewritten, except *See confidential information*, which follows
   their profile when they are in one. In no profile they keep it, unless
   the map is strict with exempt users (`confidential_strict`). An
   administrator who sees a confidential account and should not: put them in
   a profile without the key, or make the map strict; then apply. One who
   does not see it and should: a profile that gives it. Making someone exempt, or not, is
   giving or taking
   *Administration: Settings* in Settings → Users; say so, and say it
   gives admin rights.

## Profile name and description

The name (`acl.profile.name`) is the job of its people, one to four words,
as a person in the company says it (a job title or a department). A profile
from a snapshot starts named after the categories of its groups;
`name_source` says who named it (`person`, `ai`, `heuristic`). The
description (`acl.profile.description`) is one sentence: what the profile
lets its people do, and what it does not that a reader would check
(accounting, invoicing, purchases, sales, settings). When asked, propose
both from its groups. Never write over a name a person wrote
(`name_source = person`) nor over a description already written, and never
repeat the name in the description. Boards and pickers show the name.

## Things worth pointing out

- Somebody who can change other people's access without being an
  administrator.
- A profile with a single person: their groups may be extra groups of a
  bigger profile.
- Write or delete on a model whose menu the person cannot open.
