# Changelog

What changes for people who use this module, one section per published version, newest first. The heading is the git tag.

## owl1-3.0.67_owl2-3.0.67_owl3-3.0.67 (2026-12-28)

- First public release. Permission maps: profiles of groups, each person in one profile (or one per company), extra groups kept per person, and a history of what Odoo held each time a map is put in force.
- Several companies: each profile can be limited to some companies; putting the map in force sets the companies of each person and narrows each group to the companies where the person has it.
- Safeguards and selectors only narrow: they never widen what another group already sees, on every Odoo version.
- A person who reads a model only through selectors reads, groups by and exports only the fields the selector lists.
- The AI that names profiles and words the questions before putting a map in force is for administrators only.
