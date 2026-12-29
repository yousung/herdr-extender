# Contributing

## Add a language

1. Copy `mods/herdr-extender/locales/en.json` to `<code>.json` in the same folder, such as `ja.json` or `pt-BR.json`.
2. Set `_language` to the language's own name, such as `日本語`, and add yourself to `_translators` if you like.
3. Translate the values. Leave the keys and the names in braces, such as `{time}`, as they are. `time.am` and `time.pm` may use any of `{h12}`, `{h24}`, and `{mm}`.
4. Run `python3 scripts/check_locales.py`.

You may also translate a new bot's first files: copy `lib/herdr_extender/templates/en` to a folder named after the same code.

No code changes: the mod finds the file by itself, follows the system language, and shows English for a key you leave out. So a partial translation is welcome, too.

To see it in Herdr, run `sh install.sh` and click the language name at the top of the Routines screen.

## Change the code

```sh
PYTHONPATH=lib python3 -m unittest discover -s tests -t .
node --test tests/screens.test.js tests/bot-settings.test.js
herdr-app check mods/herdr-extender
```

`herdr-app check` only proves that the files load; try the screens in the app, too.

`lib/` holds the schedule, the bots and the runs, and uses only Python's standard library. `mods/herdr-extender/` holds the screens; it only calls the `herdr-extender` command. Text that people see goes in `locales/en.json`, never in the code.

## License

What you contribute is under the [Apache License 2.0](LICENSE), like the rest.
