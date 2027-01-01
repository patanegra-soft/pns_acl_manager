# Changelog

What changes for people who use this module, one section per published version, newest first. The heading is the git tag.

## owl1-3.0.80_owl2-3.0.80_owl3-3.0.80 (2027-01-01)

- Importing a map or its restrictions says which fields of the file are not known here.
- A profile, person, selector or confidential account that is refused no longer stops the import: it is said, and the rest goes in.

## owl1-3.0.79_owl2-3.0.79_owl3-3.0.79 (2026-12-30)

- Groups board: dropping a group on a profile that already had it left the card twice, the next moves unsaved and a warning about discarding changes. It now moves like a person's card.
- After moving a card, the board and the figures of the left panel are read again.

## owl1-3.0.78_owl2-3.0.78_owl3-3.0.78 (2026-12-30)

- A person and a profile of the map in force warn about pending changes only when there are some.
- The safeguard form no longer shows fixed notices.

## owl1-3.0.77_owl2-3.0.77_owl3-3.0.77 (2026-12-30)

- New safeguard, off until a map turns it on: Only accounting reads the whole accounting. Whoever invoices without the accounting features no longer reads payroll, banks or other people's vendor bills; customer invoices, their own invoices and the payments of these stay.
- Except who has, a new field on safeguards: the groups left out. Without it they work as before.

## owl1-3.0.76_owl2-3.0.76_owl3-3.0.76 (2026-12-30)

- Deleting a profile, copying onto a map or undoing its changes no longer fails right after a map was put in force with questions.
- Odoo 20: importing a map or its restrictions from a file works.

## owl1-3.0.75_owl2-3.0.75_owl3-3.0.75 (2026-12-30)

- Shorter help on Strict with exempt users.

## owl1-3.0.74_owl2-3.0.74_owl3-3.0.74 (2026-12-30)

- Strict with exempt users, a new choice on each map, off by default. On: a Settings administrator reads the confidential information only when a profile of the map gives it, and putting the map in force takes it from the others. Off: those in no profile keep what they hold, as until now.
- The boards keep the order you give the profiles: an empty profile no longer goes to the end, and the profiles a filter hides stay in their place.
- The rows of the left panel of the boards can be dragged up and down to change that order.
- Importing a map keeps its first profile first; it could end up last.

## owl1-3.0.72_owl2-3.0.72_owl3-3.0.72 (2026-12-30)

- Copying onto a map that already has work saves that map first as another one, so nothing is lost by copying the wrong thing.
- Copying from the history says beforehand when a record has no map (those from before 3.0.70): its profiles are made again with other names.
- After copying onto the map in force, the dialog says person by person what is pending: who would get or lose which groups.

## owl1-3.0.71_owl2-3.0.71_owl3-3.0.71 (2026-12-30)

- Export restrictions and Import restrictions, in the Tools of any map: only its safeguards, confidential accounts and confidential contacts travel, so they can be tried apart from the profiles. Importing adds them to the map you choose and leaves its profiles, groups and people as they are; taking out what the file does not have is an option.

## owl1-3.0.70_owl2-3.0.70_owl3-3.0.70 (2026-12-30)

- Cancel pending changes, in the Tools of the map in force: the map goes back to how it was last applied, after listing one by one what is undone. On a map not in force, Discard changes does the same and Accept changes sets the point to come back to. Nobody's permissions in Odoo change.
- The history keeps the map put in force too, with its profiles: Copy onto a map brings that map back as it was, or what Odoo held right before, as you choose.
- Importing a map no longer leaves out exempt people: See confidential information follows their profile since 3.0.68.

## owl1-3.0.69_owl2-3.0.69_owl3-3.0.69 (2026-12-30)

- Odoo 14 and 15: the Users board opens again when there are exempt people (3.0.68 left it blank with an error).

## owl1-3.0.68_owl2-3.0.68_owl3-3.0.68 (2026-12-29)

- See confidential information follows the profile for exempt people too (Settings administrators): in a profile of the map, putting it in force gives them the key or takes it away; nothing else of theirs changes, and an exempt person in no profile keeps what they hold.
- On the Users board, an exempt card is dragged onto a profile to put the person in it, and an exempt person can be taken out of the map like anybody else.

## owl1-3.0.67_owl2-3.0.67_owl3-3.0.67 (2026-12-28)

- First public release. Permission maps: profiles of groups, each person in one profile (or one per company), extra groups kept per person, and a history of what Odoo held each time a map is put in force.
- Several companies: each profile can be limited to some companies; putting the map in force sets the companies of each person and narrows each group to the companies where the person has it.
- Safeguards and selectors only narrow, on every Odoo version: they never widen what another group already sees, and a person who reads a model only through selectors reads, groups by and exports only the fields the selector lists.
- The AI that names profiles and words the questions before putting a map in force is for administrators only.
