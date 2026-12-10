# Installing Agentic Commerce Plugins for Gemini CLI

Use the generated release bundles; no conversion is needed for installation. See [the release installation guide](INSTALL-RELEASE.md#gemini-cli) for exact tag selection and for plugins that are only on the default branch, such as `commerce-agent-workflows`.

From a checkout of the intended release:

```shell
gemini extensions install ./dist/gemini/x402-agentic-payments
gemini extensions install ./dist/gemini/trusted-agent-protocol
gemini extensions list
```

The path is positional. There is no `--path` install flag. Review the folder-trust and extension-consent prompts; `--consent` does not answer the folder-trust prompt. To work directly on a bundle during development, use `gemini extensions link ./dist/gemini/<plugin>`.

Installing the repository URL directly installs the root UCP extension. The other 18 extensions are separate directories under `dist/gemini/`; they are not all installed by the gallery entry.

Each bundle includes `gemini-extension.json`, `GEMINI.md`, `skills/`, hook configuration, and any `scripts/`, `audit/`, `evals/`, `references/`, and `templates/` resources. Keep the directory intact. Local installations do not follow new GitHub releases automatically.

## Secret check

Each bundle has an advisory hook in `hooks/hooks.json`. It warns when a written or edited file seems to contain a key or token, and it never blocks the edit. It needs Python on the path as `python3` or `python`. In v1.1.1 and earlier the file was in the wrong place and the hook did not run; reinstall the extension from the default branch or a later release to get it.

Gemini CLI needs its own sign-in or API key to start a session. Google has moved some account types to Antigravity CLI; see the notice in the [Gemini CLI documentation](https://geminicli.com/docs/) and, if it applies, [INSTALL-ANTIGRAVITY.md](INSTALL-ANTIGRAVITY.md).

## Maintainer conversion

```shell
python scripts/convert.py --platform gemini
python scripts/validate.py
```

The converter maps Claude tool/event names and hook paths to Gemini equivalents. Platform support evolves; use the [official extension reference](https://geminicli.com/docs/extensions/reference/) when changing the converter. See [PUBLISH-GEMINI.md](PUBLISH-GEMINI.md) for the repository's UCP gallery entry.
