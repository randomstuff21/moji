---
name: update-dictionary
description: Publish a fresh copy of Moji's Japanese dictionary (JMdict) and pin it in the code. Use about once a month, or when the user asks to update the dictionary. Publishing needs the user's OK each time.
---

# Updating the dictionary

Do this about once a month: the JMdict licence requires regular updates. Publishing needs my OK each time. **Never replace or delete a published dictionary**, because released versions of Moji depend on it.

1. Download a fresh `dictionary.zip` from upstream's [`dictionary-latest`](https://github.com/rtr46/meikipop/releases/tag/dictionary-latest) release. Never use the `dictionary.pkl` on my PC. It may contain dictionaries I imported.
2. Inspect it without unpickling. The zip must hold only `dictionary.pkl`, and this must print nothing (Git Bash). If anything looks odd, stop and tell me.
   `venv/Scripts/python -I -X utf8 -m pickletools dictionary.pkl | grep -E '^ *[0-9]+: .{1,6} +(GLOBAL|STACK_GLOBAL|INST|OBJ|NEWOBJ|NEWOBJ_EX|REDUCE|BUILD|EXT[124]|PERSID|BINPERSID)'`
3. Check that the data sources and licenses in `scripts/build_dictionary.py` and the last release's notes haven't changed.
4. Publish the zip unchanged as a new release `dictionary-YYYY-MM-DD` on `randomstuff21/moji`, marked as a pre-release so it never becomes "Latest". Copy the credits from the last one.
5. Download it back without being signed in and compare the SHA-256.
6. Update `DICTIONARY_RELEASE` and `DICTIONARY_SHA256` in `dictionary/customdict.py` together, then run `tests.test_dictionary_download`.
