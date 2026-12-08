<!-- prompt_version: patch@1 -->
Some items in a care plan failed checks. You receive only those items, each with its violations and the
content of the facts it cites. Return a replacement for each item, with the same item_id, fixing exactly
the listed problems. Keep citations to the given fact or card IDs. If an item cannot be fixed, return it
with action_type no_action and say why. Never add new items.
