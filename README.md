# pns_acl_manager — Access control manager for Odoo

> **PATANEGRA Soft** (https://patanegra.com). Part of **Patanegra Soft Suite**.
> Apache License 2.0 — see [LICENSE](LICENSE) and [NOTICE](NOTICE).

One tree, every Odoo version we test, the same tests: `common/` holds the
shared code and each `stacks/owlN/` what one generation of Odoo needs.

Agentic module. It does not replace Odoo security: it says **who holds which
Odoo groups**, and writes that. A **permission map** holds the profiles that
apply at one time; **one map is in force**. Each person sits in **one
profile** of a map, plus their extra groups.

Ships `ai.agent` `pns_acl_manager`: names and describes each profile (**Propose names and descriptions**) and
words, in the user's language, the questions about changes made by hand
before a map is put in force (**Ask the agent**). Pins `@pns_acl_manager` on
Chatboo/MCP at runtime (`acl_security`).

Apps sheet: [`common/static/description/index.html`](common/static/description/index.html).

## Install

Depends on `pns_base` and `pns_ai_mcp` (Patanegra Soft Suite). On `main`,
`./install_flat.sh <series> <dir>` builds the flat module of one series; the
branches `14.0` to `20.0` are that result, ready for the addons path. Install
`pns_acl_manager`, open **ACL Manager**, take a **Snapshot**. Nothing changes
in Odoo until a map is put in force.

## The words

One concept, one word: the model, its fields, the English screen and the
Spanish catalog say the same thing.

| Concept | Model | Spanish |
|---------|-------|---------|
| Permission map | `acl.map` | Mapa de permisos |
| Profile | `acl.profile` | Perfil |
| Member (a person in a profile, with extra groups) | `acl.profile.member` | Miembro |
| Profile group | `acl.profile.group` | Grupo del perfil |
| Selector | `acl.selector` | Selector |
| History | `acl.history` | Histórico |
| Log | `acl.event` | Registro |
| Snapshot | `acl.snapshot.wizard` | Instantánea |
| In force | `acl.map.in_force` | En vigor |
| Exempt | `res.users.acl_exempt_reason` | Exento |

## A profile is what its people share

Almost everybody differs from the next person in one or two groups, so
"who holds exactly the same" makes a profile per person. A profile here is
**what a group of people share**; the difference stays on the person as
**extra groups** (`acl.profile.member.extra_group_ids`). A person's groups =
profile + extra groups. A group may be in several profiles of the same map.

Groups are stored as *picks*: a group that another one already implies is
left out. What Odoo gives every internal user is never added or removed.

## Several companies

In Odoo a person's groups are the same in every company they enter; which
companies they enter is `company_ids`, and Odoo's own multi-company rules
hide the rest. So a member also says **the companies they work in**
(`acl.profile.member.company_ids`). Putting the map in force writes them as
the user's companies, keeps the company they work in now if it is still
theirs, and shows companies gained and lost next to groups. Left empty, the
person keeps their companies: a map made before never touches them. The
snapshot reads each person's companies; the history keeps them by name, and
so does an exported map. One map serves the whole database: a profile is
valid in any company, the person says where. A company changed in Odoo by
hand marks the person *changed by hand*; putting in force again writes what
the map says.

**A different job in another company** (Sales in North, Accounting in
South): the same person sits in one profile per company, each with its
companies, and no company in two of them (*Another profile in other
companies* on the member). Odoo gives groups to the person, not to the
person in a company, so they hold both profiles. Putting the map in force
writes one rule for everybody per model a profile opens in some of the
person's companies only: there, for that operation, they reach the rows of
the companies of the profiles that open it, and the rows without a company.
What every internal user has opens a model everywhere. The rules are written
from what the map left when put in force (an edit waits for *Apply pending
changes*) and follow, when Odoo starts, a module installed later. Limits:
only models with a stored `company_id` are narrowed; what companies share
(contacts, products) is not split; menus follow groups and show in every
company.

Groups are never switched when somebody changes company in the selector:
since Odoo 13 several companies are active at once, it would write the user
while they work, and the history would fill with changes nobody decided.

## Snapshot

**Snapshot** reads Odoo and joins people whose picks differ in at most
*Differences allowed* groups. It keeps what they share as the profile and
the rest as each person's extras, so putting that map in force leaves
everybody as they were. Each profile starts named after the categories of
its groups; **Propose names and descriptions** gives it the job of its
people and one sentence with what it lets them do. The agent never renames
a profile a person named, nor writes over a description.

## Put in force

Nothing reaches Odoo until **Put in force** (or **Apply pending changes**
on the map in force), in the map's Tools. Only a map is put in force. The
last step runs in the background with a progress window (`pns.progress.job`
of `pns_base`), in one transaction:

1. What Odoo holds **now** is copied to the history (read from Odoo, not
   from the map), and the map itself with it.
2. The map is written for everybody it manages.
3. The map becomes the one in force; the log says so.

If anything fails, nothing is kept: no history, nobody changes. The window
ends with who gains and loses what.

Before that, groups changed in Odoo by hand since the map in force was put
in force are asked about, case by case: **gained** (add to extra groups, add
to the profile, take away),
**lost** (give it back, or accept the loss if it was an extra group), **not
in the map** (which profile, or none) and **archived** (take out or leave).
Groups people of the map hold that no profile or extra group gives are
asked about too, also the first time a map is put in force: **outside the
map**, one case per group (keep as extra groups, or take away with what
comes only with it). These cases come with nothing marked: each needs an
answer before going on, so a click through never keeps a hidden group. The map shows how many people hold such groups.
The code fixes the answers; the default keeps what Odoo holds. **Ask the
agent** words each case in the user's language and may pick another of the
allowed answers. Then the second step shows who gains and loses what.

## Undo what is pending

A map is edited in place: a card moved is saved at once and waits on the map.
Beside it the map keeps its **original** (`original_json`): what it held when
it was last put in force or applied or, on a map not in force, when it was
made or last accepted. What changed is read by comparing the two, never from
a list of changes. In the map's Tools:

- **Cancel pending changes** (the map in force) and **Discard changes** (any
  other): the map goes back to its original, all at once. Before the last
  button it says, one by one, what is undone: who goes back to which profile,
  which groups a profile gives again, which profiles come back.
- **Accept changes** (a map not in force): what it holds now is its original.

Only the map is written: these changes had not reached Odoo, and what somebody
changed by hand in Odoo is not touched. Names, descriptions and colours of
profiles are not permissions and stay. What no longer exists in Odoo is left
out. A new user who joined by *Join new users* is no change. If the map is
edited while the list is open, nothing is done and it says so. A map in force
that had changes waiting when 3.0.70 came has no original until it is applied.

## History

`acl.history` holds the map put in force, with its profiles, and everything
about permissions right before each put in
force: every internal user's groups (exempt included, for reference; they
are never restored), the groups, access rows and rules made by hand. It is
**never changed nor deleted**. From a record: **Copy onto a map** or
**Export**. A group made by hand that is gone can be made again, with
nobody in it. Copying asks which of the two: the map with its own profiles,
or what Odoo held right before (profiles are then made by joining people who
held nearly the same, each named after the categories of its groups: a record
from before 3.0.70 has only this, and the dialog says so). Going back is two acts, kept apart: copy the record
onto a map, then put that map in force.

## Access rows (the CSV)

Access rows and record rules go with the groups. Maps never write them
(safeguards and selectors are the exceptions, below and in UI): a
module's rows come back with its `-u`, and touching them would reach the
exempt users too. Hand-made groups, rows and rules are made in Odoo as
usual; a map only says who holds them. Importing a map writes no rows.

## Safeguards

Odoo leaves some holes open by default: for instance, anybody who sells
reads every payment, also those to suppliers, banks and employees. A
**safeguard** (`acl.safeguard`, menu *Safeguards*) is a record rule for one
such hole. Each comes **off**; turned on, it narrows what one group reads in
one model, and every other group that reads that model (read from the access
rows installed, not named in the code) is left as it was. It is one rule for
everybody that only cuts: it never widens what another group sees, not even a
group with a limit of its own. Turned off, or when ACL Manager is
uninstalled, its rules go.

A map says which safeguards it turns on (tab *Safeguards* of the map), as it
says its profiles. Putting the map in force turns those on and every other
one off; on the map in force a change is pending until *Apply pending
changes*. Copying, exporting and importing a map carry its safeguards by
code, and the history keeps which were on. An exported file lists every
safeguard with `enabled` true or false (an entry without it, from an older
file, is on) and says what each one is (name, model, group, filter) for
whoever reads it. Importing keeps the rule a safeguard already has there,
and warns when the file filters otherwise or when one turned on needs a
model or a group not installed there (it stays off). A safeguard the
database lacks is made from the file, when the file says its model, group
and filter; one that does not fit there (a field the model lacks) is left
out and told.

A safeguard is a row: its model, the group it narrows (by the external id
its module gives it, so a file can name it in any database) and its filter.
ACL Manager brings some (`CATALOG` in `models/acl_safeguard.py`, their words
translated); an update writes them again and they cannot be changed nor
deleted. Anybody who administers the maps makes more in the *Safeguards*
menu, or asks the AI to propose one. Saving checks that the filter is an
Odoo domain and, when the model is installed, that it reads fields the model
has. A safeguard turned on is turned off (taken away from the map in force)
before its model, group or filter change. *Except who has* names groups left
out: with it, everybody of the group narrowed is narrowed unless they have
one of those, whatever other group they read the model through. One whose model or group is not
installed shows as not available and cannot be turned on, so ACL Manager
depends on no business module.

It brings two. *Sales read only customer payments*, and *Only accounting
reads the whole accounting* (`own_invoices`): Odoo opens every journal entry,
payroll and banks included, to anybody who invoices, and every vendor bill to
anybody who buys. Turned on, whoever has neither the accounting features
(`account.group_account_readonly`) nor the billing administration reads the
customer invoices their groups allow, the other invoices they are
responsible for or made, and the payments of all these (without them the
invoice would not open on Odoo 14 to 16). One switch covers invoices, journal
items, payments, bank statements and the invoice analysis. From Odoo 17 a
vendor bill has no person responsible: there only who made it counts. Analytic
items and the figures of the accounting dashboard are not covered.

These rules, the confidential information's
and the selectors' are the only ones ACL Manager writes.

A **selector** (`acl.selector`) lets a profile pick records of a model in
other forms without its menus or form. It makes a group and a read access
row, and a rule only when it has a domain: without one it adds no limit of
its own and a limit the person has through another group stays. Its
*Readable fields* are the only ones such a person reads, groups by or
exports. Filtering by another field still works, because pickers send the
domains of the forms: someone could learn whether a row with a given value
exists, never read the value.

Brought by ACL Manager:

- *Sales read only customer payments* (`account.payment`, sales users).

## Confidential information

One key, the group *See confidential information*, opens what a map marks
confidential: its confidential accounts and its confidential contacts. It
goes in the profiles that may read them (management, accounting). Whoever
does not hold it does not see them, nor anything that names them.

### Confidential accounts

Some accounts only management and accounting should read: entertainment
expenses, directors' pay, partner loans, whatever the company says. A map
lists them (tab *Confidential accounts*), as it lists its profiles and
safeguards: one row per account code, or per start of a code (`629` covers
`6290000` and the subaccounts made later), with why. The group *See
confidential information* goes in the profiles that may read them.

Putting the map in force writes one record rule for everybody per model
that holds an account. The models are read from the fields installed, not
listed: `account.account` by its code, every stored model with a stored
field pointing at an account (journal items, analytic lines, journals,
payments, budgets, a module installed later), plus two paths a field cannot
say (an entry through its lines, a bank account through its journal).
Whoever does not hold the group does not read those accounts in the chart
nor any record that points at one: for them the account is not there.
When Odoo starts, the rules held are compared with the models installed
(names and filters) and written again if they differ: a module installed
later does not open a gap, and nobody has to apply the map. One worker
writes.

The company gets no rule: a list that would hide a company of the database
(one of its default accounts starts with a listed code) is refused before
anything is written. **Tools → Count what it hides** says, model by model, how
many rows go, in the background; the plan of putting the map in force
shows the same count before the last button. Nothing of it is kept on the
map, so it is never stale. Look there for
configuration (taxes, fiscal positions, stock locations): Odoo computes
with the rows the person reads.
Lines without account (an invoice's
sections and notes) and journals without default account are not hidden.
Credit lines and cards fit (`5201`, `5202` in a Spanish chart); ordinary
banks (`572`) do not: every payment goes through a bank, so their payments
would go with them. A rule for everybody, not
for a group: Odoo adds up the rules of groups, so a sales or purchase rule
would open them again. On the map in force a change is pending until *Apply
pending changes*; a map without any takes the rules away. The map warns
when nobody in it holds the group.

The rules name the account code, not a field of the account: ACL Manager
does not depend on accounting, and without it no rule is written. They do
not hide what does not point at those accounts: a purchase order stays
visible.
Exempt users (Settings administrators) are not changed by a map, except this
key: in a profile of the map, they get *See confidential information* or lose
it as their profile says; in no profile, see *Exempt users*. Copying, exporting and
importing a map carry the codes, with every account each one covers for
whoever reads the file; importing warns when a code covers no account there,
or when accounting is not installed. The history keeps the codes held.

### Confidential contacts

Some customers or suppliers are special financial operations, not the
ordinary cycle: the buyer of a building, a lender. A map lists them (tab
*Confidential contacts*): a company, or a person without company, with why.
A company covers its contacts, also those added later. The map refuses a
company of the database and a contact who logs in, or has one under it:
hiding them would hide their own documents or that person.

Putting the map in force writes one rule for everybody per model installed
that names a contact, read from the fields installed: `res.partner`, every
stored model with a stored field pointing at a contact (bank accounts,
entries, journal items, payments, orders, opportunities, deliveries, stock
moves, tasks, messages, a module installed later), and an entry through its
lines. Wizards and the contact a user is made of are left out. Whoever does
not hold the key does not read the contact nor any record that points at
it: for them the contact is not there. Records without contact are not
hidden. The same check when Odoo starts, and the same count, as for
accounts.

A rule hides the record, not a copy of the name typed elsewhere (an order
line that says it, a mail). Code that reads as the system (`sudo()`) is not
held back by any rule; the AI's code never reads so.

A contact has no technical id: an exported file says who it is by name, tax
id and reference, and importing finds it by tax id, then reference, then
exact name. One not found, or found twice, is left out and told. The
history keeps the contacts held.

## Limits

- **A rule hides records, not words.** A confidential contact or account is
  gone from every record that points at it. Its name typed as free text
  elsewhere (an order line, the body of a mail, a note) is not: no record
  rule reads text.
- **Code that reads as the system is not held back.** Odoo's `sudo()` skips
  every record rule, these included: a report or a module that reads so may
  show what the person could not read. The AI's code never reads so: it
  reads as the person who asks.
- **Messages follow their document.** A message on a hidden document is
  hidden with it; one that names a confidential contact as author or
  recipient is hidden too.
- **One tool for groups.** ACL Manager writes each person's groups when a
  map is put in force. Another module that also writes them on its own
  schedule (OCA `base_user_role` and its roles, for instance) would undo it,
  and a map would undo that module's work: install one of the two.

## Exempt users

No map rewrites their groups: portal and public users, the superuser,
anybody who is not an internal user, and Settings administrators. One
exception: *See confidential information* follows their profile when they are
in one. In no profile, each map says it with **Strict with exempt users**
(`confidential_strict`):

- **Off** (default): they keep the key if they hold it. For a company that
  trusts whoever runs its system with everything.
- **On**: only a profile gives it; putting the map in force takes it from the
  others. For a company where whoever runs the system must not read payroll
  or banks. It is an order, not a lock: whoever administers Settings can give
  the key back to themselves; the map then counts them as pending, and
  applying takes it away again.

Copying, exporting and importing the map carry it; restrictions alone do not
(who reads does not travel with them).
`res.users._acl_is_exempt()` says who; `acl_exempt_reason` says why. To
make someone exempt, give them *Administration: Settings*; there is no
button here on purpose, it would hand out admin rights.

## UI

Top-level app **ACL Manager** (Settings only). Menu: Permission maps ·
Exempt users · History · Log.

Everything hangs from the map: **map → profiles → groups and users of each
profile**. A person's groups are managed through their profile, never group
by group: moving a person to another profile gives them its groups and takes
the old ones when the map is put in force. Access rows and record rules stay
with Odoo and its modules; ACL Manager does not show nor change them.

One rule for buttons: **Tools**, no selector inside. In a list, what is
general; in a form, what acts on that record (the wizard gets its id). Tools
is the only piece of JavaScript (a button next to Create on Odoo 14, the gear
menu on 17 and later) and it opens one wizard, `acl.tools.wizard`, written in
Python and XML. Forms have no header buttons.

- **Permission maps** — Tools in the list: Snapshot, Import. Tools in a map's
  form: **Put in force** / **Apply pending changes**, **Cancel pending changes**
  / **Discard changes**, **Accept changes**, Copy, Export, **Export
  restrictions**, **Import restrictions**, Propose
  names and descriptions (the job of each profile's people, only where a
  machine named it, and one sentence with what it lets them do, only where
  the description is empty; the name is what boards and pickers show). Odoo's **Duplicate** is the same
  as Copy: the whole map. The form says whether the map is in force, with
  pending changes or changes made by hand, and lists its **profiles**; each
  profile holds its groups and its users. Two boards move them by dragging,
  on that map:
  - **Users**: one column per profile, one card per person. A last column
    shows the exempt users; drag one onto a profile to put the person in it
    (only *See confidential information* follows that profile for them).
  - **Groups**: one column per profile, one card per group; **+** to add.
  - On both, drag a column by its title, or a row of the left panel, to
    change the order of the profiles. The order is kept on the map.
- **History** — Tools in a record's form: Copy onto a map, Export.
- **Exempt users**, **Log** (a chip per kind).

## Export and import

JSON with `what` (`acl.map` or `acl.history`), no version. People go by
login, module groups by XML id, hand-made groups by name. An import makes a
new map, not in force; what is not in the instance is left out and said. A
history file makes two: what Odoo held, and the map put in force then.

**Copying onto a map that exists** empties it. What it held is saved first in
another map, unless it is kept already: it is as its original, or it is a copy
nobody edited. At the end the dialog names that map and, on the map in force,
says person by person what is pending: what Odoo holds now and the copy does
not give, or the other way round.

**Restrictions alone** (`acl.restrictions`): the safeguards, confidential
accounts and confidential contacts of a map, without profiles, groups or
people, to try them apart. *Export restrictions* and *Import restrictions* are
in the Tools of any map, in force or not. They come onto that map as if
somebody edited it: on the map in force they wait to be applied, and can be
cancelled. They are added; nothing is taken out unless *Take out what the
file does not have* is on. A map or a history file works too: only that part
is read. Who holds *See confidential information* does not travel: it is a
group of each profile.

## Knowledge + agent

- Seed agent `pns_acl_manager` — wire providers under AI → Agents
- Contexts `acl_security`, `acl_diagnosis` — runtime pin `@pns_acl_manager`
- **No ACL Chatboo skills**

## Layout

`common/` + `stacks/owl1|owl2|owl3/pns_acl_manager/` (merged by `install_flat.sh`):
`owl1` for Odoo 14-15, `owl2` for 16-19, `owl3` for 20 and later. Outside
`static/src`, `owl3` is byte for byte `owl2` (`unit_tests/test_owl3_stack.py`).

## Odoo versions

| Series | Stack | Status | The suite on it |
| :--- | :--- | :--- | :--- |
| 14.0 | `owl1` | Tested. Flat branch published. | [AI for Odoo 14 Community](https://www.patanegra.com/odoo-14-ai.html) |
| 15.0 | `owl1` | Tested. Flat branch published. | [AI for Odoo 15 Community](https://www.patanegra.com/odoo-15-ai.html) |
| 16.0 | `owl2` | Tested. Flat branch published. | [AI for Odoo 16 Community](https://www.patanegra.com/odoo-16-ai.html) |
| 17.0 | `owl2` | Tested. Flat branch published. | [AI for Odoo 17 Community](https://www.patanegra.com/odoo-17-ai.html) |
| 18.0 | `owl2` | Tested. Flat branch published. | [AI for Odoo 18 Community](https://www.patanegra.com/odoo-18-ai.html) |
| 19.0 | `owl2` | Tested. Flat branch published. | [AI for Odoo 19 Community](https://www.patanegra.com/odoo-19-ai.html) |
| 20.0 | `owl3` | Tested. Flat branch published. | [AI for Odoo 20 Community](https://www.patanegra.com/odoo-20-ai.html) |
| 13.0 and older | — | Not supported. | |

Patanegra Soft Suite starts where its AI can run. Odoo 13 has no OWL, which the AI chat is built on. Odoo 8 to 10 run on Python 2, and Odoo 11 and 12 on Python 3.5; the AI engine needs Python 3.7. The suite keeps three stacks (`owl1` for 14.0 and 15.0, `owl2` for 16.0 to 19.0, `owl3` for 20.0 and later) and none for older series.

## Tests

| Where you are | What runs |
| :--- | :--- |
| `main` (multi-version tree) | `python -m pytest unit_tests`, with no Odoo. |
| A flat branch (`14.0` … `20.0`) | The Odoo tests in `tests/`: `odoo-bin -d <db> -i pns_acl_manager --test-enable --test-tags /pns_acl_manager --stop-after-init`. The unit tests live on `main`. |

## License, marks, training

Apache-2.0. PATANEGRA Soft™ and PATANEGRA Soft Suite™ are trademarks of
PATANEGRA Soft SL; this license does not grant them.

TDM / AI training is allowed (TDMRep `tdm-reservation = 0`). See NOTICE.

## Security

See [SECURITY.md](SECURITY.md). Bugs, ideas and questions: [CONTRIBUTING.md](CONTRIBUTING.md).
